import os
import requests
import math
from datetime import datetime
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

import database

class ApiFootballClient:
    def __init__(self, rapidapi_key=None):
        # Load from tenant-specific key, fallback to global .env
        self.api_key = rapidapi_key if rapidapi_key else os.getenv("FOOTBALL_API_KEY")
        self.base_url = "https://v3.football.api-sports.io"
        self.headers = {
            'x-apisports-key': self.api_key
        }

    def calculate_season(self, date_str):
        # Match Laravel logic: (month < 6) ? year - 1 : year
        dt = datetime.strptime(date_str, "%Y-%m-%d")
        return dt.year - 1 if dt.month < 6 else dt.year

    def fetch_fixtures(self, date, league_id=None):
        params = {'date': date, 'status': 'NS'}
        if league_id:
            params['league'] = league_id
            params['season'] = self.calculate_season(date)
            
        r = requests.get(f"{self.base_url}/fixtures", params=params, headers=self.headers)
        res = r.json().get('response', [])
        return res

    def fetch_stats(self, team_id, league_id, season):
        params = {'team': team_id, 'league': league_id, 'season': season}
        r = requests.get(f"{self.base_url}/teams/statistics", params=params, headers=self.headers)
        return r.json().get('response')

    def fetch_h2h(self, team1, team2, last=5):
        params = {'h2h': f"{team1}-{team2}", 'last': last}
        r = requests.get(f"{self.base_url}/fixtures/headtohead", params=params, headers=self.headers)
        return r.json().get('response', [])

    def fetch_odds_by_date(self, date, bookmaker_id=11):
        """Fetch all odds for a specific date and bookmaker (Bulk)"""
        all_odds = []
        page = 1
        total_pages = 1
        
        while page <= total_pages:
            params = {'date': date, 'bookmaker': bookmaker_id, 'page': page}
            r = requests.get(f"{self.base_url}/odds", params=params, headers=self.headers)
            if r.status_code == 200:
                data = r.json()
                all_odds.extend(data.get('response', []))
                total_pages = data.get('paging', {}).get('total', 1)
                page += 1
            else:
                break
        return all_odds

    def fetch_odds_by_fixture(self, fixture_id):
        """Fetch odds for a single fixture (VIP/Priority fallback)"""
        params = {'fixture': fixture_id}
        r = requests.get(f"{self.base_url}/odds", params=params, headers=self.headers)
        return r.json().get('response', [])

    def get_popular_leagues(self):
        return [
            {'id': 39, 'name': 'Premier League', 'country': 'England'},
            {'id': 140, 'name': 'La Liga', 'country': 'Spain'},
            {'id': 78, 'name': 'Bundesliga', 'country': 'Germany'},
            {'id': 135, 'name': 'Serie A', 'country': 'Italy'},
            {'id': 61, 'name': 'Ligue 1', 'country': 'France'},
            {'id': 2, 'name': 'UEFA Champions League', 'country': 'World'},
            {'id': 3, 'name': 'UEFA Europa League', 'country': 'World'},
            {'id': 40, 'name': 'Championship', 'country': 'England'},
            {'id': 141, 'name': 'Segunda División', 'country': 'Spain'},
            {'id': 79, 'name': '2. Bundesliga', 'country': 'Germany'},
            {'id': 136, 'name': 'Serie B', 'country': 'Italy'},
            {'id': 62, 'name': 'Ligue 2', 'country': 'France'},
            {'id': 88, 'name': 'Eredivisie', 'country': 'Netherlands'},
            {'id': 94, 'name': 'Primeira Liga', 'country': 'Portugal'},
            {'id': 144, 'name': 'Jupiler Pro League', 'country': 'Belgium'},
            {'id': 203, 'name': 'Süper Lig', 'country': 'Turkey'},
            {'id': 179, 'name': 'Premiership', 'country': 'Scotland'},
            {'id': 119, 'name': 'Superliga', 'country': 'Denmark'},
            {'id': 197, 'name': 'Super League 1', 'country': 'Greece'},
            {'id': 207, 'name': "Super League", 'country': 'Switzerland'},
            {'id': 71, 'name': 'Série A', 'country': 'Brazil'},
            {'id': 128, 'name': 'Liga Profesional', 'country': 'Argentina'},
            {'id': 253, 'name': 'MLS', 'country': 'USA'},
            {'id': 262, 'name': 'Liga MX', 'country': 'Mexico'},
            {'id': 307, 'name': 'Pro League', 'country': 'Saudi Arabia'},
            {'id': 98, 'name': 'J1 League', 'country': 'Japan'},
            {'id': 292, 'name': 'K League 1', 'country': 'South Korea'},
        ]

class StrictEngine:
    def __init__(self, client, tenant_id='DEFAULT_CLIENT'):
        self.api = client
        self.tenant_id = tenant_id

    def poisson(self, k, lamb):
        if lamb <= 0: return 1.0 if k == 0 else 0.0
        return (math.pow(lamb, k) * math.exp(-lamb)) / math.factorial(k)

    def analyze(self, fixture, league_id, season):
        try:
            home = fixture['teams']['home']
            away = fixture['teams']['away']
            fixture_id = fixture['fixture']['id']
            
            # Priority Tiers (Match Laravel)
            tier1_ids = [39, 48, 140, 135, 78, 61, 94, 88, 2, 3, 848]
            tier2_ids = [40, 141, 136, 79, 62, 45, 48, 253]
            
            is_priority = league_id in tier1_ids or league_id in tier2_ids
            
            # 1. DEEP ANALYSIS (Strength Delta)
            h_stats = self.api.fetch_stats(home['id'], league_id, season)
            a_stats = self.api.fetch_stats(away['id'], league_id, season)
            h2h = self.api.fetch_h2h(home['id'], away['id'])
            
            strength_analysis = self.deep_analyze_match(fixture, h_stats, a_stats, h2h)
            
            # 2. MARKET ANALYSIS (Wisdom of Odds)
            odds_data = self.api.fetch_odds_by_fixture(fixture_id)
            market_tips = []
            if odds_data:
                market_tips = self.quick_analyze_match(odds_data[0])
            
            # 3. MERGE & FILTER
            final_tips = {}
            confidence = 0
            
            # If priority league, rely heavily on strength delta
            if is_priority and strength_analysis:
                final_tips.update(strength_analysis['tips'])
                confidence = 75 # Base for priority
            
            # Add or refine using market tips
            for t in market_tips:
                m_type = t['market_type']
                if m_type not in final_tips or is_priority:
                     final_tips[m_type] = t['tip']
                     if t['odds'] > 0:
                         confidence = max(confidence, round((1 / t['odds']) * 100))

            if not final_tips:
                return None

            return {
                'teams': {'home': home['name'], 'away': away['name']},
                'league': fixture['league']['name'],
                'confidence': f"{confidence}%" if confidence > 0 else "N/A",
                'tips': final_tips
            }
        except Exception as e:
            print(f"Error analyzing fixture: {e}")
            return None

    def calculate_form_points(self, stats):
        if not stats or stats.get('form') is None: return 0
        form_str = stats['form'][-5:] # Last 5
        points = 0
        for char in form_str:
            if char == 'W': points += 3
            elif char == 'D': points += 1
        return points

    def deep_analyze_match(self, fixture, h_stats, a_stats, h2h):
        if not h_stats or not a_stats: return None
        
        h_points = self.calculate_form_points(h_stats)
        a_points = self.calculate_form_points(a_stats)
        
        # Strength = Base 5 + Form Points
        h_strength = h_points + 5
        a_strength = a_points + 5
        
        # Adjust per H2H
        home_id = fixture['teams']['home']['id']
        for m in h2h:
            winner = None
            gh = m.get('goals', {}).get('home')
            ga = m.get('goals', {}).get('away')
            
            if gh is not None and ga is not None:
                if gh > ga: winner = m['teams']['home']['id']
                elif ga > gh: winner = m['teams']['away']['id']
            
            if winner == home_id: h_strength += 1
            elif winner is not None: a_strength += 1

        tips = {}
        # 1X2 Logic (Matches Laravel analyzeMatch)
        if h_strength >= a_strength + 3: tips['1X2'] = '1'
        elif a_strength >= h_strength + 3: tips['1X2'] = '2'
        elif abs(h_strength - a_strength) <= 1: tips['1X2'] = 'X'
        
        # Double Chance
        if h_strength >= a_strength: tips['DC'] = '1X'
        else: tips['DC'] = 'X2'
        
        # Goals (Simple threshold)
        if (h_strength + a_strength) > 15: tips['O/U 2.5'] = 'Over'
        elif (h_strength + a_strength) < 10: tips['O/U 2.5'] = 'Under'
        
        # Correct Score (Plausible based on delta)
        sh = 1; sa = 1
        if h_strength > a_strength + 5: sh, sa = 2, 0
        elif h_strength > a_strength + 2: sh, sa = 2, 1
        elif a_strength > h_strength + 5: sh, sa = 0, 2
        elif a_strength > h_strength + 2: sh, sa = 1, 2
        tips['CS'] = f"{sh}-{sa}"
        
        return {'tips': tips}

    def quick_analyze_match(self, odds_entry):
        potential_tips = []
        if not odds_entry or 'bookmakers' not in odds_entry: return []
        
        # Use 1xBet style mapping
        bookmaker = odds_entry['bookmakers'][0]
        for bet in bookmaker['bets']:
            market_type = None
            if bet['name'] in ['Match Winner', '1X2', 'Full Time Result']: market_type = '1X2'
            elif bet['name'] in ['Goals Over/Under', 'Total Goals']: market_type = 'O/U 2.5'
            elif bet['name'] == 'Double Chance': market_type = 'DC'
            elif bet['name'] in ['Both Teams To Score', 'BTTS']: market_type = 'BTTS'
            
            if market_type:
                values = bet['values']
                # Sort by lowest odds (highest probability)
                values.sort(key=lambda x: float(x['odd']))
                best = values[0]
                
                odd_val = float(best['odd'])
                # Baseline quality filter from Laravel
                if 1.20 <= odd_val <= 3.20:
                    tip_val = self.normalize_tip(best['value'], market_type)
                    potential_tips.append({
                        'market_type': market_type,
                        'tip': tip_val,
                        'odds': odd_val
                    })
        return potential_tips

    def normalize_tip(self, raw, market_type):
        raw = str(raw).upper().strip()
        if market_type == '1X2':
            if 'HOME' in raw: return '1'
            if 'AWAY' in raw: return '2'
            if 'DRAW' in raw: return 'X'
        if market_type == 'DC':
            if 'HOME' in raw and 'DRAW' in raw: return '1X'
            if 'AWAY' in raw and 'DRAW' in raw: return 'X2'
            if 'HOME' in raw and 'AWAY' in raw: return '12'
        if market_type == 'O/U 2.5':
            if 'OVER' in raw: return 'Over'
            if 'UNDER' in raw: return 'Under'
        if market_type == 'BTTS':
            if 'YES' in raw: return 'Goal-Goal'
            if 'NO' in raw: return 'No-Goal'
        return raw

    def find_freebies(self, date, limit=30):
        print(f"Finding high-accuracy freebies for {date}...")
        
        # 1. Fetch Bulk Odds (1xBet) - Optimized as per Laravel
        bulk_odds = self.api.fetch_odds_by_date(date, 11)
        odds_map = {o['fixture']['id']: o for o in bulk_odds if 'fixture' in o}
        print(f"Mapped {len(odds_map)} fixtures with available 1xBet odds.")

        all_fixtures = self.api.fetch_fixtures(date)
        if not all_fixtures: return []
        
        import random
        random.shuffle(all_fixtures)
        
        results = []
        count = 0
        
        for f in all_fixtures:
            if count >= limit: break
            
            f_id = f['fixture']['id']
            # Only use if odds are available (Market Wisdom preference for freebies)
            if f_id not in odds_map: continue
            
            analysis = self.analyze(f, f['league']['id'], f['league']['season'])
            if analysis:
                results.append(analysis)
                count += 1
                print(f"Found {count}/{limit}: {analysis['teams']['home']} vs {analysis['teams']['away']} ({analysis['confidence']})")
        return results

    def get_probs(self, ex_h, ex_a):
        h_probs = [self.poisson(i, ex_h) for i in range(6)]
        a_probs = [self.poisson(i, ex_a) for i in range(6)]
        
        p_win = 0; p_draw = 0; p_loss = 0
        for h in range(6):
            for a in range(6):
                p = h_probs[h] * a_probs[a]
                if h > a: p_win += p
                elif h == a: p_draw += p
                else: p_loss += p
        return p_win * 100, p_draw * 100, p_loss * 100

    def generate_tips(self, ex_h, ex_a, w, d, l, h_s, h_c, a_s, a_c):
        tips = {}
        
        # Pull dynamic thresholds using tenant_id
        win_t = float(database.get_setting(self.tenant_id, 'win_threshold', 50))
        over_t = float(database.get_setting(self.tenant_id, 'over_threshold', 2.75))
        btts_t = float(database.get_setting(self.tenant_id, 'btts_threshold', 1.1))

        # 1X2
        if w > win_t: tips['1X2'] = '1'
        elif l > win_t: tips['1X2'] = '2'
        elif d > 32 and abs(ex_h - ex_a) < 0.2: tips['1X2'] = 'X'
        
        # BTTS
        if h_s > btts_t and a_s > btts_t and h_c > 1.0 and a_c > 1.0: tips['BTTS'] = 'Yes'
        elif ex_h < 0.8 or ex_a < 0.8: tips['BTTS'] = 'No'
        
        # O/U
        total = ex_h + ex_a
        if total > over_t: tips['O/U 2.5'] = 'Over'
        elif total < 2.1: tips['O/U 2.5'] = 'Under'
        
        if total > 1.85: tips['O/U 1.5'] = 'Over'
        
        # CS
        sh = int(round(ex_h))
        sa = int(round(ex_a))
        if abs(ex_h - ex_a) < 0.25:
            sh = sa = 1 if (ex_h + ex_a) > 2.0 else 0
        tips['CS'] = f"{sh}-{sa}"
        
        return tips
