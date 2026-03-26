import os
import time
import requests
import json
import threading
import socket
import sys
from datetime import datetime, timedelta
from dotenv import load_dotenv
from strict_engine import ApiFootballClient, StrictEngine
import database

# Load environment variables from .env file
load_dotenv()

# ==========================================
# SECURITY: DOMAIN AUTHORIZATION
# ==========================================
def check_domain_authorization():
    # 1. Check Wholesale License Status (Kill-switch / Expiry)
    licensed, reason = database.is_software_licensed()
    if not licensed:
        print(f"❌ SYSTEM LOCK: {reason}", flush=True)
        return False

    # 2. Check Domain Lock
    license_data = database.get_system_license()
    if not license_data:
        return True # Fallback if no license seeded yet

    authorized_domain = license_data.get('authorized_domain')
    if not authorized_domain or authorized_domain in ['localhost', '127.0.0.1', '']:
        return True # Dev mode or no lock set

    try:
        hostname = socket.gethostname()
        local_ip = socket.gethostbyname(hostname)
        
        print(f"🔒 SaaS Security Check: Running on {hostname} ({local_ip})", flush=True)
        print(f"🔒 Authorized Domain: {authorized_domain}", flush=True)

        if authorized_domain in [hostname, local_ip, 'localhost', '127.0.0.1']:
            return True
        
        # In a high-stakes 10k job, we would also verify current PUBLIC IP
        print(f"❌ UNAUTHORIZED HOST: {hostname} ({local_ip})", flush=True)
        return False
    except Exception as e:
        print(f"🔒 Security check error: {e}", flush=True)
        return True # Fallback to allow startup if network check fails
# ==========================================

# ==========================================
# LOAD TOKEN FROM ENVIRONMENT
# ==========================================
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
# ==========================================

BASE_URL = f"https://api.telegram.org/bot{TOKEN}"

client = ApiFootballClient()
engine = StrictEngine(client)

# State tracking
USER_STATES = {}
USER_DATA = {}
STATE_LOCK = threading.Lock()

def set_user_state(chat_id, state):
    with STATE_LOCK:
        USER_STATES[chat_id] = state

def get_user_state(chat_id):
    with STATE_LOCK:
        return USER_STATES.get(chat_id)

def set_user_data(chat_id, key, value):
    with STATE_LOCK:
        if chat_id not in USER_DATA:
            USER_DATA[chat_id] = {}
        USER_DATA[chat_id][key] = value

def get_user_data(chat_id, key=None):
    with STATE_LOCK:
        data = USER_DATA.get(chat_id, {})
        if key:
            return data.get(key)
        return data

def clear_user_data(chat_id):
    with STATE_LOCK:
        USER_DATA[chat_id] = {}

def send_message(chat_id, text, reply_markup=None):
    url = f"{BASE_URL}/sendMessage"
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

def set_bot_commands():
    url = f"{BASE_URL}/setMyCommands"
    commands = [
        {'command': 'start', 'description': 'Welcome and instructions'},
        {'command': 'today', 'description': 'Today\'s top league analysis'},
        {'command': 'predict', 'description': 'Guided step-by-step prediction'},
        {'command': 'stats', 'description': 'Deep stats for a league'},
        {'command': 'leagues', 'description': 'List popular league IDs'},
        {'command': 'freebiestoday', 'description': 'Top-rated free tips'},
        {'command': 'activate', 'description': 'Activate subscription'},
        {'command': 'refer', 'description': 'Invite friends and earn access'},
        {'command': 'support', 'description': 'Support & Contact'},
        {'command': 'contactdeveloper', 'description': 'Contact developer'}
    ]
    payload = {'commands': json.dumps(commands)}
    try:
        r = requests.post(url, data=payload)
        print(f"✅ Bot commands registered: {r.json()}", flush=True)
    except Exception as e:
        print(f"❌ Error registering commands: {e}", flush=True)

def answer_callback(callback_query_id, text=None):
    url = f"{BASE_URL}/answerCallbackQuery"
    payload = {'callback_query_id': callback_query_id}
    if text:
        payload['text'] = text
    requests.post(url, json=payload)

def get_league_keyboard():
    leagues = client.get_popular_leagues()
    keyboard = []
    # Create rows of 2 buttons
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
    next_day = (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%d")
    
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
    # Create a keyboard for numbers 5, 10, 15, 20, 25, 30
    counts = [5, 10, 15, 20, 25, 30]
    keyboard = []
    # Two buttons per row
    for i in range(0, len(counts), 2):
        row = [
            {'text': f"{counts[i]} Matches", 'callback_data': f"fb_{counts[i]}"},
            {'text': f"{counts[i+1]} Matches", 'callback_data': f"fb_{counts[i+1]}"}
        ]
        keyboard.append(row)
    
    # Also add individual numbers if they want custom? 
    # Let's keep it simple with these 6 options or maybe just 1-30 is too many buttons.
    # The user said 1 to 30. Let's provide a few common ones and a way to type it?
    # Or just 10 buttons 3, 5, 10, 15, 20, 25, 30.
    return json.dumps({'inline_keyboard': keyboard})

def parse_natural_date(text):
    text = text.lower().strip()
    now = datetime.now()
    
    if text == 'today':
        return now.strftime("%Y-%m-%d")
    if text == 'tomorrow':
        return (now + timedelta(days=1)).strftime("%Y-%m-%d")
    
    # Check for weekdays
    weekdays = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']
    if text in weekdays:
        target_idx = weekdays.index(text)
        current_idx = now.weekday()
        days_ahead = target_idx - current_idx
        if days_ahead <= 0: days_ahead += 7
        return (now + timedelta(days=days_ahead)).strftime("%Y-%m-%d")
    
    # Try parsing YYYY-MM-DD
    try:
        datetime.strptime(text, "%Y-%m-%d")
        return text
    except:
        return None

def process_leagues(chat_id, leagues, date):
    send_message(chat_id, f"⏳ Analyzing stats for {len(leagues)} league(s)...")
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
        send_message(chat_id, f"No qualifying games found for {date} with ultra-strict criteria.")
    else:
        full_text = f"✅ *Analysis for {date}*\n\n" + "\n\n".join(results)
        if len(full_text) > 4000:
            for i in range(0, len(full_text), 4000):
                send_message(chat_id, full_text[i:i+4000])
        else:
            send_message(chat_id, full_text)

def process_freebies(chat_id, count):
    send_message(chat_id, f"🔍 Searching all leagues globally for the best {count} predictions. This may take a minute...")
    date = datetime.now().strftime("%Y-%m-%d")
    freebies = engine.find_freebies(date, limit=count)
    
    if not freebies:
        send_message(chat_id, "❌ No qualifying games found today with ultra-strict criteria.")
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
        # Handle message length limits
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
                send_message(chat_id, chunk)
        else:
            send_message(chat_id, full_text)

def handle_callback(update):
    query = update['callback_query']
    query_id = query['id']
    chat_id = query['message']['chat']['id']
    data = query['data']
    
    try:
        if data.startswith("lg_"):
            league_id = data.split("_")[1]
            state = get_user_state(chat_id)
            
            if state == 'AWAITING_LEAGUE_FOR_TODAY':
                answer_callback(query_id, "Analyzing...")
                date = datetime.now().strftime("%Y-%m-%d")
                process_leagues(chat_id, [int(league_id)], date)
                set_user_state(chat_id, None)
                
            elif state == 'AWAITING_LEAGUE_FOR_PREDICT':
                answer_callback(query_id)
                set_user_data(chat_id, 'league_id', int(league_id))
                set_user_state(chat_id, 'AWAITING_DATE_FOR_PREDICT')
                send_message(chat_id, "Great! Now, for which date do you want the analysis?", reply_markup=get_date_keyboard())

            elif state == 'AWAITING_LEAGUE_FOR_STATS':
                answer_callback(query_id, "Analyzing...")
                date = datetime.now().strftime("%Y-%m-%d")
                process_leagues(chat_id, [int(league_id)], date)
                set_user_state(chat_id, None)
            
            else:
                # State might have expired or been cleared
                answer_callback(query_id, "Session expired. Please start again.")
                send_message(chat_id, "❌ This session has expired or the selection is no longer valid. Please use /today or /predict to start over.")

        elif data.startswith("dt_"):
            date_val = data.split("_")[1]
            state = get_user_state(chat_id)
            
            if date_val == 'custom':
                answer_callback(query_id)
                send_message(chat_id, "Please type the date (e.g., 'today', 'tomorrow', or '2025-03-15')")
            else:
                league_id = get_user_data(chat_id, 'league_id')
                if league_id and state == 'AWAITING_DATE_FOR_PREDICT':
                    answer_callback(query_id, "Analyzing...")
                    process_leagues(chat_id, [league_id], date_val)
                    set_user_state(chat_id, None)
                    clear_user_data(chat_id)
                else:
                    answer_callback(query_id, "Session expired.")
                    send_message(chat_id, "❌ Session expired. Please start again with /predict.")

        elif data.startswith("fb_"):
            count = int(data.split("_")[1])
            answer_callback(query_id, f"Finding {count} picks...")
            process_freebies(chat_id, count)
            set_user_state(chat_id, None)

    except Exception as e:
        print(f"Error in handle_callback: {e}")
        # Always try to answer callback to stop loading spinner
        try:
            answer_callback(query_id, "An error occurred.")
        except:
            pass

def handle_update(update):
    try:
        # Handle Button Clicks
        if 'callback_query' in update:
            handle_callback(update)
            return
            
        msg = update.get('message')
        if not msg: return
        
        chat_id = msg['chat']['id']
        username = msg.get('from', {}).get('username', 'Unknown')
        first_name = msg.get('from', {}).get('first_name', 'User')
        
        text = msg.get('text', '').strip()
        print(f"DEBUG: Message from {username} ({chat_id}): '{text}'", flush=True)
        
        # Handle Referrals in /start
        referrer_id = None
        if text.startswith('/start') and len(text.split()) > 1:
            arg = text.split()[1]
            if arg.startswith('ref_'):
                try:
                    referrer_id = int(arg.replace('ref_', ''))
                except:
                    pass
                    
        # Log user and activity to database
        database.log_user('DEFAULT_CLIENT', chat_id, username, first_name, referrer_id)
        
        if not text: return
        
        # Command Handling
        if text.startswith('/'):
            cmd = text.split()[0].lower()
            print(f"DEBUG: Command detected: {cmd}", flush=True)
            database.log_command('DEFAULT_CLIENT', chat_id, cmd)
            
            # Allow /start and /activate even if not subscribed
            if cmd == '/start':
                lic = database.get_system_license()
                db_name = lic.get('bot_nickname') if lic else None
                bot_name = db_name if db_name else database.get_setting('DEFAULT_CLIENT', 'bot_nickname', 'Ultra-Strict Predictor')
                # In production, this URL should be the actual server URL /tma
                tma_url = os.getenv("TMA_URL", "https://your-domain.com/tma")
                
                welcome = (
                    f"👋 *Welcome to the {bot_name}!*\n\n"
                    "I use a high-precision statistical engine to find the safest tips.\n\n"
                    "⚠️ *Subscription Required*: You need an API Key to use this bot.\n"
                    "Use /activate to activate your subscription and start using the bot.\n\n"
                    "🚀 *NEW*: Try our new **Visual Dashboard** for a premium experience!"
                )
                
                
                db_link = lic.get('support_link') if lic else None
                support_link = db_link if db_link else 'https://wa.me/2348121855275'
                
                reply_markup = {
                    'inline_keyboard': [
                        [{'text': '📱 Open Web Dashboard', 'web_app': {'url': tma_url}}],
                        [{'text': '🔑 Activate Key', 'callback_data': 'btn_activate'}],
                        [{'text': '💬 Support', 'url': support_link}]
                    ]
                }
                send_message(chat_id, welcome, reply_markup=json.dumps(reply_markup))
                set_user_state(chat_id, None)
                return

            elif cmd == '/activate':
                parts = text.split()
                if len(parts) < 2:
                    set_user_state(chat_id, 'AWAITING_ACTIVATION_KEY')
                    send_message(chat_id, "🔑 *Please send your Activation Key.* \n\n(Key should be 12 alphanumeric characters)")
                    return
                key = parts[1].upper()
                success, msg = database.activate_user('DEFAULT_CLIENT', chat_id, key)
                send_message(chat_id, msg)
                return

            elif cmd == '/contactdeveloper' or cmd == '/support':
                lic = database.get_system_license()
                db_link = lic.get('support_link') if lic else None
                support_url = db_link if db_link else database.get_setting('DEFAULT_CLIENT', 'support_link', 'https://wa.me/2348121855275')
                contact_info = (
                    "👨‍💻 *Support & Contact*\n\n"
                    "For assistance, account issues, or custom inquiries, please reach out via our official link:\n\n"
                    f"💬 *Support Link:* [Click Here]({support_url})\n\n"
                    "Our team is available to help you with activation or any technical questions."
                )
                send_message(chat_id, contact_info)
                return

            elif cmd == '/refer':
                bot_username = "forebetstoday_bot" # Ideally fetch from bot info, but hardcoding for now
                # Or try to get it from context if we had one. Let's assume this for now.
                ref_link = f"https://t.me/{bot_username}?start=ref_{chat_id}"
                ref_msg = (
                    "🎉 *Referral Program*\n\n"
                    "Invite your friends and earn premium access!\n\n"
                    "For every friend who joins using your link and activates a key, you will receive **+7 DAYS** of free premium access.\n\n"
                    f"🔗 *Your Referral Link:*\n`{ref_link}`\n\n"
                    "Share this link to start earning rewards!"
                )
                send_message(chat_id, ref_msg)
                return

            # Check subscription for all other commands
            if not database.is_user_active('DEFAULT_CLIENT', chat_id):
                send_message(chat_id, "❌ *Access Denied*\nYour subscription is inactive or expired. Please provide a valid API Key using `/activate <key>`.")
                return

            if cmd == '/today':
                set_user_state(chat_id, 'AWAITING_LEAGUE_FOR_TODAY')
                send_message(chat_id, "Which league would you like to analyze for today?", reply_markup=get_league_keyboard())
                
            elif cmd == '/predict':
                set_user_state(chat_id, 'AWAITING_LEAGUE_FOR_PREDICT')
                send_message(chat_id, "First, select a league for your prediction:", reply_markup=get_league_keyboard())
                
            elif cmd == '/stats':
                set_user_state(chat_id, 'AWAITING_LEAGUE_FOR_STATS')
                send_message(chat_id, "Select a league to see today's deep stats:", reply_markup=get_league_keyboard())

            elif cmd == '/leagues':
                leagues = client.get_popular_leagues()
                text_msg = "🏆 *Popular Leagues:*\n\n"
                for l in leagues:
                    text_msg += f"- {l['name']} ({l['country']}): `{l['id']}`\n"
                send_message(chat_id, text_msg)
                
            elif cmd == '/freebiestoday':
                set_user_state(chat_id, 'AWAITING_FREEBIES_COUNT')
                send_message(chat_id, "How many high-quality predictions would you like to see today? (Select up to 30)", reply_markup=get_freebies_count_keyboard())
                
            else:
                send_message(chat_id, "❓ *Unknown Command*\nI don't recognize that command. Try /start to see what I can do.")
                
        # State-based Message Handling
        else:
            state = get_user_state(chat_id)
            if state == 'AWAITING_FREEBIES_COUNT':
                if text.isdigit():
                    count = int(text)
                    if 1 <= count <= 30:
                        process_freebies(chat_id, count)
                        set_user_state(chat_id, None)
                    else:
                        send_message(chat_id, "❌ Please choose a number between 1 and 30.")
                else:
                    send_message(chat_id, "❌ Please enter a valid number (1-30) or use the buttons.")

            elif state == 'AWAITING_DATE_FOR_PREDICT':
                date = parse_natural_date(text)
                if date:
                    league_id = get_user_data(chat_id, 'league_id')
                    process_leagues(chat_id, [league_id], date)
                    set_user_state(chat_id, None)
                    clear_user_data(chat_id)
                else:
                    send_message(chat_id, "❌ I didn't recognize that date. Try 'today', 'tomorrow', or 'YYYY-MM-DD'.")
            
            elif state == 'AWAITING_ACTIVATION_KEY' or (len(text) == 12 and text.isalnum()):
                print(f"DEBUG: Activation attempt with: {text}", flush=True)
                success, msg = database.activate_user('DEFAULT_CLIENT', chat_id, text.upper())
                if success:
                    send_message(chat_id, f"✅ *Success!*\n{msg}")
                    set_user_state(chat_id, None)
                else:
                    send_message(chat_id, f"{msg}")
                    # Clear state if they were in it, but only on success? No, let them keep trying if they made a typo
            
            else:
                # Catch-all for normal messages that aren't keys and have no state
                send_message(chat_id, "👋 I'm a specialized statistical bot. Please use commands like /today or /predict to get tips.\n\n"
                                     "Not sure where to start? Try /start")
    except Exception as e:
        print(f"Error handling update: {e}")

def main_loop():
    last_update_id = 0
    print("Bot is starting (Multi-Threaded Mode)...", flush=True)
    
    while True:
        try:
            url = f"{BASE_URL}/getUpdates"
            params = {'offset': last_update_id + 1, 'timeout': 30}
            r = requests.get(url, params=params)
            
            if r.status_code == 200:
                updates = r.json().get('result', [])
                for update in updates:
                    last_update_id = update['update_id']
                    
                    # Spawn a new thread for each update
                    t = threading.Thread(target=handle_update, args=(update,))
                    t.start()
            else:
                print(f"Warning: Unexpected status code {r.status_code} from Telegram API: {r.text}", flush=True)
            
        except Exception as e:
            print(f"Error in main loop: {e}", flush=True)
            
        time.sleep(0.5)

if __name__ == "__main__":
    if not TOKEN or "YOUR_" in TOKEN:
        print("Error: Please set your TELEGRAM_BOT_TOKEN in the script.")
    elif not check_domain_authorization():
        print("Shutting down due to unauthorized host.", flush=True)
        sys.exit(1)
    else:
        set_bot_commands()
        main_loop()
