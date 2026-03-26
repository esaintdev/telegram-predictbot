import os
import requests
import json
import threading
from datetime import datetime, timedelta
from strict_engine import ApiFootballClient, StrictEngine
import database

# State tracking (In memory for simplicity, though DB/Redis is better for scalable SaaS)
USER_STATES = {}
USER_DATA = {}
STATE_LOCK = threading.Lock()

def set_user_state(tenant_id, chat_id, state):
    with STATE_LOCK:
        if tenant_id not in USER_STATES:
            USER_STATES[tenant_id] = {}
        USER_STATES[tenant_id][chat_id] = state

def get_user_state(tenant_id, chat_id):
    with STATE_LOCK:
        return USER_STATES.get(tenant_id, {}).get(chat_id)

def set_user_data(tenant_id, chat_id, key, value):
    with STATE_LOCK:
        if tenant_id not in USER_DATA:
            USER_DATA[tenant_id] = {}
        if chat_id not in USER_DATA[tenant_id]:
            USER_DATA[tenant_id][chat_id] = {}
        USER_DATA[tenant_id][chat_id][key] = value

def get_user_data(tenant_id, chat_id, key=None):
    with STATE_LOCK:
        data = USER_DATA.get(tenant_id, {}).get(chat_id, {})
        if key:
            return data.get(key)
        return data

def clear_user_data(tenant_id, chat_id):
    with STATE_LOCK:
        if tenant_id in USER_DATA:
            USER_DATA[tenant_id][chat_id] = {}

def send_message(bot_token, chat_id, text, reply_markup=None):
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {
        'chat_id': chat_id, 
        'text': text, 
        'parse_mode': 'Markdown'
    }
    if reply_markup:
        payload['reply_markup'] = reply_markup
    
    try:
        r = requests.post(url, json=payload)
        return r.json()
    except Exception as e:
        print(f"Error sending message: {e}")
        return None

def answer_callback(bot_token, callback_query_id, text=None):
    url = f"https://api.telegram.org/bot{bot_token}/answerCallbackQuery"
    payload = {'callback_query_id': callback_query_id}
    if text:
        payload['text'] = text
    requests.post(url, json=payload)

def get_league_keyboard(client):
    leagues = client.get_popular_leagues()
    keyboard = []
    for i in range(0, len(leagues), 2):
        row = []
        l1 = leagues[i]
        row.append({'text': f"{l1['name']}", 'callback_data': f"lg_{l1['id']}"})
        if i + 1 < len(leagues):
            l2 = leagues[i+1]
            row.append({'text': f"{l2['name']}", 'callback_data': f"lg_{l2['id']}"})
        keyboard.append(row)
    return json.dumps({'inline_keyboard': keyboard})

def get_date_keyboard():
    today = datetime.now().strftime("%Y-%m-%d")
    tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    keyboard = [
        [
            {'text': "Today", 'callback_data': f"dt_{today}"},
            {'text': "Tomorrow", 'callback_data': f"dt_{tomorrow}"}
        ],
        [
            {'text': "Specific Date (type it)", 'callback_data': "dt_custom"}
        ]
    ]
    return json.dumps({'inline_keyboard': keyboard})

def get_freebies_count_keyboard():
    counts = [5, 10, 15, 20, 25, 30]
    keyboard = []
    for i in range(0, len(counts), 2):
        row = [
            {'text': f"{counts[i]} Matches", 'callback_data': f"fb_{counts[i]}"},
            {'text': f"{counts[i+1]} Matches", 'callback_data': f"fb_{counts[i+1]}"}
        ]
        keyboard.append(row)
    return json.dumps({'inline_keyboard': keyboard})

def parse_natural_date(text):
    text = text.lower().strip()
    now = datetime.now()
    if text == 'today': return now.strftime("%Y-%m-%d")
    if text == 'tomorrow': return (now + timedelta(days=1)).strftime("%Y-%m-%d")
    weekdays = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']
    if text in weekdays:
        target_idx = weekdays.index(text)
        current_idx = now.weekday()
        days_ahead = target_idx - current_idx
        if days_ahead <= 0: days_ahead += 7
        return (now + timedelta(days=days_ahead)).strftime("%Y-%m-%d")
    try:
        datetime.strptime(text, "%Y-%m-%d")
        return text
    except:
        return None

def process_leagues(tenant_id, bot_token, chat_id, leagues, date, client, engine):
    send_message(bot_token, chat_id, f"⏳ Analyzing stats for {len(leagues)} league(s)...")
    results = []
    season = client.calculate_season(date)
    
    for l_id in leagues:
        try:
            fixtures = client.fetch_fixtures(date, l_id)
            if not fixtures: continue
            
            league_name = next((l['name'] for l in client.get_popular_leagues() if l['id'] == int(l_id)), f"ID {l_id}")
            league_header = f"🏆 *{league_name}*\n"
            league_results = []
            
            for f in fixtures:
                analysis = engine.analyze(f, l_id, season)
                if analysis and analysis.get('tips'):
                    res_str = f"⚽ *{analysis['teams']['home']} vs {analysis['teams']['away']}*\n"
                    res_str += f"📈 Confidence: *{analysis['confidence']}*\n"
                    for market, tip in analysis['tips'].items():
                        res_str += f"• {market}: *{tip}*\n"
                    league_results.append(res_str)
            
            if league_results:
                results.append(league_header + "\n".join(league_results))
        except Exception as e:
            print(f"Error processing league {l_id}: {e}")

    if not results:
        send_message(bot_token, chat_id, f"No qualifying games found for {date} with ultra-strict criteria.")
    else:
        full_text = f"✅ *Analysis for {date}*\n\n" + "\n\n".join(results)
        if len(full_text) > 4000:
            for i in range(0, len(full_text), 4000):
                send_message(bot_token, chat_id, full_text[i:i+4000])
        else:
            send_message(bot_token, chat_id, full_text)

def process_freebies(tenant_id, bot_token, chat_id, count, engine):
    send_message(bot_token, chat_id, f"🔍 Searching all leagues globally for the best {count} predictions. This may take a minute...")
    date = datetime.now().strftime("%Y-%m-%d")
    freebies = engine.find_freebies(date, limit=count)
    
    if not freebies:
        send_message(bot_token, chat_id, "❌ No qualifying games found today with ultra-strict criteria.")
    else:
        header = f"🎁 *Ultra-Strict Freebies Today*\nTop {len(freebies)} high-probability picks found globally:\n\n"
        results = []
        for i, f in enumerate(freebies, 1):
            res_str = f"{i}. ⚽ *{f['teams']['home']} vs {f['teams']['away']}*\n"
            res_str += f"   📈 Confidence: *{f['confidence']}*\n"
            res_str += f"   🏆 {f['league']}\n"
            for market, tip in f['tips'].items():
                res_str += f"   • {market}: *{tip}*\n"
            results.append(res_str)
        
        full_text = header + "\n".join(results)
        if len(full_text) > 4000:
            chunks = []
            current_chunk = header
            for res in results:
                if len(current_chunk) + len(res) + 2 > 4000:
                    chunks.append(current_chunk)
                    current_chunk = res + "\n\n"
                else:
                    current_chunk += res + "\n\n"
            chunks.append(current_chunk)
            for chunk in chunks:
                send_message(bot_token, chat_id, chunk)
        else:
            send_message(bot_token, chat_id, full_text)

def handle_callback(tenant_id, bot_token, update, client, engine):
    query = update['callback_query']
    query_id = query['id']
    chat_id = query['message']['chat']['id']
    data = query['data']
    
    try:
        if data.startswith("lg_"):
            league_id = data.split("_")[1]
            state = get_user_state(tenant_id, chat_id)
            
            if state == 'AWAITING_LEAGUE_FOR_TODAY':
                answer_callback(bot_token, query_id, "Analyzing...")
                date = datetime.now().strftime("%Y-%m-%d")
                process_leagues(tenant_id, bot_token, chat_id, [int(league_id)], date, client, engine)
                set_user_state(tenant_id, chat_id, None)
                
            elif state == 'AWAITING_LEAGUE_FOR_PREDICT':
                answer_callback(bot_token, query_id)
                set_user_data(tenant_id, chat_id, 'league_id', int(league_id))
                set_user_state(tenant_id, chat_id, 'AWAITING_DATE_FOR_PREDICT')
                send_message(bot_token, chat_id, "Great! Now, for which date do you want the analysis?", reply_markup=get_date_keyboard())

            elif state == 'AWAITING_LEAGUE_FOR_STATS':
                answer_callback(bot_token, query_id, "Analyzing...")
                date = datetime.now().strftime("%Y-%m-%d")
                process_leagues(tenant_id, bot_token, chat_id, [int(league_id)], date, client, engine)
                set_user_state(tenant_id, chat_id, None)
            
            else:
                answer_callback(bot_token, query_id, "Session expired. Please start again.")
                send_message(bot_token, chat_id, "❌ This session has expired or the selection is no longer valid. Please use /today or /predict to start over.")

        elif data.startswith("dt_"):
            date_val = data.split("_")[1]
            state = get_user_state(tenant_id, chat_id)
            
            if date_val == 'custom':
                answer_callback(bot_token, query_id)
                send_message(bot_token, chat_id, "Please type the date (e.g., 'today', 'tomorrow', or '2025-03-15')")
            else:
                league_id = get_user_data(tenant_id, chat_id, 'league_id')
                if league_id and state == 'AWAITING_DATE_FOR_PREDICT':
                    answer_callback(bot_token, query_id, "Analyzing...")
                    process_leagues(tenant_id, bot_token, chat_id, [league_id], date_val, client, engine)
                    set_user_state(tenant_id, chat_id, None)
                    clear_user_data(tenant_id, chat_id)
                else:
                    answer_callback(bot_token, query_id, "Session expired.")
                    send_message(bot_token, chat_id, "❌ Session expired. Please start again with /predict.")

        elif data.startswith("fb_"):
            count = int(data.split("_")[1])
            answer_callback(bot_token, query_id, f"Finding {count} picks...")
            process_freebies(tenant_id, bot_token, chat_id, count, engine)
            set_user_state(tenant_id, chat_id, None)

        elif data == "btn_activate":
            # Just send the prompt for activation key
            answer_callback(bot_token, query_id)
            set_user_state(tenant_id, chat_id, 'AWAITING_ACTIVATION_KEY')
            send_message(bot_token, chat_id, "🔑 *Please send your Activation Key.* \n\n(Key should be 12 alphanumeric characters)")

    except Exception as e:
        print(f"Error in handle_callback: {e}")
        try:
            answer_callback(bot_token, query_id, "An error occurred.")
        except: pass

def process_webhook(tenant_id, update):
    """
    Main stateless webhook receiver called by Flask.
    """
    # 1. Fetch Tenant Config
    license_data = database.get_system_license(tenant_id)
    if not license_data or not license_data.get('is_active'):
        print(f"Webhoook blocked: Tenant {tenant_id} is inactive or does not exist.")
        return

    # Check Kill Switch
    licensed, reason = database.is_software_licensed(tenant_id)
    if not licensed:
        print(f"Webhook blocked: Tenant {tenant_id} locked ({reason}).")
        return

    bot_token = license_data.get('bot_token')
    rapidapi_key = license_data.get('rapidapi_key')
    if not bot_token: return

    client = ApiFootballClient(rapidapi_key=rapidapi_key)
    engine = StrictEngine(client, tenant_id=tenant_id)

    try:
        if 'callback_query' in update:
            handle_callback(tenant_id, bot_token, update, client, engine)
            return
            
        msg = update.get('message')
        if not msg: return
        
        chat_id = msg['chat']['id']
        username = msg.get('from', {}).get('username', 'Unknown')
        first_name = msg.get('from', {}).get('first_name', 'User')
        text = msg.get('text', '').strip()
        
        # Log user
        referrer_id = None
        if text.startswith('/start') and len(text.split()) > 1:
            arg = text.split()[1]
            if arg.startswith('ref_'):
                try: referrer_id = int(arg.replace('ref_', ''))
                except: pass
        database.log_user(tenant_id, chat_id, username, first_name, referrer_id)
        
        if not text: return
        
        if text.startswith('/'):
            cmd = text.split()[0].lower()
            database.log_command(tenant_id, chat_id, cmd)
            
            if cmd == '/start':
                bot_name = license_data.get('bot_nickname') or 'Ultra-Strict Predictor'
                # Optional visual dashboard URL, domain typically fetched from config.
                tma_url = database.get_setting(tenant_id, 'tma_url', f"https://{license_data.get('authorized_domain', '')}/tma")
                
                welcome = (
                    f"👋 *Welcome to {bot_name}!*\n\n"
                    "I use a high-precision statistical engine to find the safest tips.\n\n"
                    "⚠️ *Subscription Required*: You need an API Key to use this bot.\n"
                    "Use /activate to activate your subscription and start using the bot.\n\n"
                    "🚀 *NEW*: Try our new **Visual Dashboard** for a premium experience!"
                )
                
                reply_markup = {
                    'inline_keyboard': [
                        [{'text': '📱 Open Web Dashboard', 'web_app': {'url': tma_url}}],
                        [{'text': '🔑 Activate Key', 'callback_data': 'btn_activate'}],
                        [{'text': '💬 Support', 'url': license_data.get('support_link') or 'https://wa.me/2348121855275'}]
                    ]
                }
                send_message(bot_token, chat_id, welcome, reply_markup=json.dumps(reply_markup))
                set_user_state(tenant_id, chat_id, None)
                return

            elif cmd == '/activate':
                parts = text.split()
                if len(parts) < 2:
                    set_user_state(tenant_id, chat_id, 'AWAITING_ACTIVATION_KEY')
                    send_message(bot_token, chat_id, "🔑 *Please send your Activation Key.* \n\n(Key should be 12 alphanumeric characters)")
                    return
                key = parts[1].upper()
                success, msg_response = database.activate_user(tenant_id, chat_id, key)
                send_message(bot_token, chat_id, msg_response)
                return

            elif cmd == '/contactdeveloper' or cmd == '/support':
                support_url = license_data.get('support_link') or 'https://wa.me/2348121855275'
                contact_info = (
                    "👨‍💻 *Support & Contact*\n\n"
                    "For assistance, please reach out via our official link:\n\n"
                    f"💬 *Support Link:* [Click Here]({support_url})\n\n"
                )
                send_message(bot_token, chat_id, contact_info)
                return

            elif cmd == '/refer':
                # Simplified referral link
                ref_link = f"https://t.me/YourBot?start=ref_{chat_id}"
                ref_msg = (
                    "🎉 *Referral Program*\n\n"
                    "Invite your friends and earn premium access!\n\n"
                    f"🔗 *Your Referral Link:*\n`{ref_link}`\n\n"
                )
                send_message(bot_token, chat_id, ref_msg)
                return

            # Check subscription
            if not database.is_user_active(tenant_id, chat_id):
                send_message(bot_token, chat_id, "❌ *Access Denied*\nYour subscription is inactive or expired. Please provide a valid API Key using `/activate <key>`.")
                return

            if cmd == '/today':
                set_user_state(tenant_id, chat_id, 'AWAITING_LEAGUE_FOR_TODAY')
                send_message(bot_token, chat_id, "Which league would you like to analyze for today?", reply_markup=get_league_keyboard(client))
                
            elif cmd == '/predict':
                set_user_state(tenant_id, chat_id, 'AWAITING_LEAGUE_FOR_PREDICT')
                send_message(bot_token, chat_id, "First, select a league for your prediction:", reply_markup=get_league_keyboard(client))
                
            elif cmd == '/stats':
                set_user_state(tenant_id, chat_id, 'AWAITING_LEAGUE_FOR_STATS')
                send_message(bot_token, chat_id, "Select a league to see today's deep stats:", reply_markup=get_league_keyboard(client))

            elif cmd == '/leagues':
                leagues = client.get_popular_leagues()
                text_msg = "🏆 *Popular Leagues:*\n\n"
                for l in leagues:
                    text_msg += f"- {l['name']} ({l['country']}): `{l['id']}`\n"
                send_message(bot_token, chat_id, text_msg)
                
            elif cmd == '/freebiestoday':
                set_user_state(tenant_id, chat_id, 'AWAITING_FREEBIES_COUNT')
                send_message(bot_token, chat_id, "How many high-quality predictions would you like to see today?", reply_markup=get_freebies_count_keyboard())
                
            else:
                send_message(bot_token, chat_id, "❓ *Unknown Command*\nI don't recognize that command. Try /start.")
                
        else:
            state = get_user_state(tenant_id, chat_id)
            if state == 'AWAITING_FREEBIES_COUNT':
                if text.isdigit() and 1 <= int(text) <= 30:
                    process_freebies(tenant_id, bot_token, chat_id, int(text), engine)
                    set_user_state(tenant_id, chat_id, None)
                else:
                    send_message(bot_token, chat_id, "❌ Please choose a number between 1 and 30.")

            elif state == 'AWAITING_DATE_FOR_PREDICT':
                date = parse_natural_date(text)
                if date:
                    league_id = get_user_data(tenant_id, chat_id, 'league_id')
                    process_leagues(tenant_id, bot_token, chat_id, [league_id], date, client, engine)
                    set_user_state(tenant_id, chat_id, None)
                    clear_user_data(tenant_id, chat_id)
                else:
                    send_message(bot_token, chat_id, "❌ I didn't recognize that date. Try 'today', 'tomorrow', or 'YYYY-MM-DD'.")
            
            elif state == 'AWAITING_ACTIVATION_KEY' or (len(text) == 12 and text.isalnum()):
                success, msg_resp = database.activate_user(tenant_id, chat_id, text.upper())
                if success:
                    send_message(bot_token, chat_id, f"✅ *Success!*\n{msg_resp}")
                    set_user_state(tenant_id, chat_id, None)
                else:
                    send_message(bot_token, chat_id, f"{msg_resp}")
            
            else:
                send_message(bot_token, chat_id, "👋 I'm a specialized statistical bot. Please use /today or /predict.")
    except Exception as e:
        print(f"Error handling update for tenant {tenant_id}: {e}")
