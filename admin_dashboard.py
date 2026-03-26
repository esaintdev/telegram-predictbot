from flask import Flask, render_template, request, redirect, url_for, session, flash
import os
import requests
from dotenv import load_dotenv

# BOOT DIAGNOSTICS: Catch errors during major module imports
DEBUG_LOG_FILE = "/Users/mac/Documents/Clients/telegram-bot/boot_error.log"
try:
    import database
    import bot_engine
except Exception as e:
    import traceback
    with open(DEBUG_LOG_FILE, "a") as f:
        import datetime
        f.write(f"--- BOOT CRASH {datetime.datetime.now()} [PID {os.getpid()}] ---\n")
        f.write(traceback.format_exc() + "\n")
    raise e

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("ADMIN_SECRET_KEY", "super-secret-key-multi-tenant")

@app.errorhandler(Exception)
def handle_exception(e):
    import traceback
    return f"<h1>🛠 SaaS Debugger</h1><pre>{traceback.format_exc()}</pre>", 500

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

def send_telegram_message(chat_id, text):
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    payload = {'chat_id': chat_id, 'text': text, 'parse_mode': 'Markdown'}
    try:
        requests.post(url, json=payload)
    except Exception as e:
        print(f"Error sending message: {e}")

@app.route('/migrate_now')
def force_migration():
    try:
        database.init_db()
        return "<h1>✅ Migration Successful</h1><p>The database schema has been updated. You can now access the <a href='/master'>Master Panel</a>.</p>"
    except Exception as e:
        import traceback
        return f"<h1>❌ Migration Failed</h1><pre>{str(e)}\n\n{traceback.format_exc()}</pre>"

# Simple Auth: In a $10k job, this would be a full user system
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "admin123")
MASTER_PASSWORD = os.getenv("MASTER_PASSWORD", "superdev99")

@app.before_request
def check_software_license():
    # Public endpoints — no auth needed
    if request.path.startswith('/static') or request.path == '/login' or request.path.startswith('/webhook') or request.path == '/migrate_now':
        return None

    # Enforce Login — must have either master role or tenant_id session key
    if not session.get('tenant_id') and session.get('role') != 'master':
        return redirect(url_for('login'))

    # License Kill-switch logic
    tenant_id = session.get('tenant_id', 'DEFAULT_CLIENT')
    if session.get('role') == 'master':
        return None # Master bypasses per-tenant license lock

    is_licensed, reason = database.is_software_licensed(tenant_id)
    if not is_licensed:
        return f"Software License Revoked: {reason}. Please contact support.", 403

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        user = request.form.get('username')
        pw = request.form.get('password')
        
        # 1. Check Master Login
        if user == 'master' and pw == MASTER_PASSWORD:
            session['role'] = 'master'
            session.pop('tenant_id', None)
            return redirect(url_for('master_clients'))
        
        # 2. Check Client Logins (Dynamically from system_license table)
        licenses = database.get_all_system_licenses()
        for lic in licenses:
            # Table Schema: 0:client_id ... 13:admin_username, 14:admin_password
            if user == lic[13] and pw == lic[14]:
                session['tenant_id'] = lic[0]
                session.pop('role', None) # Clear master role if logging as client
                return redirect(url_for('dashboard'))
                
        flash("Invalid Credentials")
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

@app.route('/')
def dashboard():
    tenant_id = session.get('tenant_id')
    if not tenant_id:
        return redirect(url_for('login'))
        
    stats = database.get_stats(tenant_id)
    daily_stats = database.get_daily_stats(tenant_id)
    keys = database.get_api_keys(tenant_id)
    lic = database.get_system_license(tenant_id)
    
    stats = {
        'total_users': stats[0],
        'total_commands': stats[1],
        'unused_keys': stats[2]
    }
    
    return render_template('dashboard.html', 
                          stats=stats,
                          keys=keys,
                          daily_stats=daily_stats,
                          lic=lic,
                          now=database.datetime.now())

@app.route('/master')
@app.route('/master/clients')
def master_clients():
    if session.get('role') != 'master': return redirect(url_for('login'))
    
    licenses_raw = database.get_all_system_licenses()
    licenses = []
    for r in licenses_raw:
        licenses.append({
            'client_id': r[0], 'license_key': r[1], 'authorized_domain': r[2], 'authorized_ip': r[3],
            'expiry_date': r[4], 'is_active': r[5], 'last_check': r[6], 'bot_token': r[7],
            'rapidapi_key': r[8], 'bot_nickname': r[9], 'support_link': r[10], 'billing_amount': r[11],
            'next_billing_date': r[12], 'admin_username': r[13], 'admin_password': r[14], 'logo_url': r[15]
        })
    return render_template('master_clients.html', licenses=licenses, active_page='clients')

@app.route('/master/analytics')
def master_analytics():
    if session.get('role') != 'master': return redirect(url_for('login'))
    
    import sqlite3
    conn = sqlite3.connect(database.DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT SUM(CAST(billing_amount AS REAL)) FROM system_license WHERE is_active = 1")
    global_revenue = cursor.fetchone()[0] or 0.0
    cursor.execute("SELECT COUNT(*) FROM api_keys")
    global_keys = cursor.fetchone()[0]
    cursor.execute('SELECT COUNT(*) FROM users WHERE is_active = 1')
    global_users = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM usage_logs WHERE timestamp >= date('now','-1 day')")
    global_api_today = cursor.fetchone()[0]
    conn.close()
    
    return render_template('master_analytics.html', 
                           global_users=global_users, 
                           global_revenue=global_revenue,
                           global_keys=global_keys,
                           global_api_today=global_api_today,
                           active_page='analytics')

@app.route('/master/broadcast')
def master_broadcast_view():
    if session.get('role') != 'master': return redirect(url_for('login'))
    return render_template('master_broadcast.html', active_page='broadcast')

@app.route('/master/bulk_gen')
def master_bulk_view():
    if session.get('role') != 'master': return redirect(url_for('login'))
    licenses_raw = database.get_all_system_licenses()
    licenses = [{'client_id': r[0], 'bot_nickname': r[9]} for r in licenses_raw]
    return render_template('master_bulk.html', licenses=licenses, active_page='bulk')

@app.route('/master/logs')
def master_logs():
    if session.get('role') != 'master': return redirect(url_for('login'))
    logs = database.get_global_logs(limit=100)
    return render_template('master_logs.html', logs=logs, active_page='logs')

@app.route('/master/update_license', methods=['POST'])
def update_license():
    if session.get('role') != 'master': return "Unauthorized", 403
    
    cid = request.form.get('client_id')
    domain = request.form.get('authorized_domain')
    expiry = request.form.get('expiry_date')
    active = 1 if request.form.get('is_active') == 'on' else 0
    
    # SaaS White-labeling & Billing Fields
    bot_token = request.form.get('bot_token')
    rapidapi_key = request.form.get('rapidapi_key')
    bot_nickname = request.form.get('bot_nickname')
    support_link = request.form.get('support_link')
    billing_amount = request.form.get('billing_amount')
    next_billing = request.form.get('next_billing_date')
    admin_user = request.form.get('admin_username')
    admin_pass = request.form.get('admin_password')
    logo_url = request.form.get('logo_url')
    
    # Check if client already exists
    existing = database.get_system_license(cid)
    if existing:
        database.update_system_license(cid, domain, expiry, active, 
                                     bot_token, rapidapi_key, bot_nickname, 
                                     support_link, billing_amount, next_billing,
                                     admin_user, admin_pass, logo_url)
        flash(f"Configuration for {cid} updated successfully.")
    else:
        # Create new license
        database.add_system_license(cid, "LIC-" + cid.upper(), domain, expiry, 
                                  bot_token, rapidapi_key, bot_nickname, 
                                  support_link, billing_amount, next_billing,
                                  admin_user, admin_pass, logo_url)
        flash(f"New client {cid} provisioned and licensed.")
    
    return redirect(url_for('master_clients'))

@app.route('/master/broadcast', methods=['POST'])
def global_broadcast():
    if session.get('role') != 'master': return "Unauthorized", 403
    
    msg = request.form.get('broadcast_msg')
    if not msg:
        flash("Message cannot be empty")
        return redirect(url_for('master_clients'))

    def dispatch():
        licenses = database.get_all_system_licenses()
        for lic_row in licenses:
            tenant_id = lic_row[0]
            bot_token = lic_row[7]
            if bot_token:
                uids = database.get_all_active_chat_ids(tenant_id)
                for uid in uids:
                    try:
                        bot_engine.send_message(bot_token, uid, f"📣 *GLOBAL ANNOUNCEMENT*\n\n{msg}")
                    except: pass

    import threading
    threading.Thread(target=dispatch).start()
    
    flash("Global broadcast initiated in background.")
    return redirect(url_for('master_clients'))

@app.route('/master/bulk_generate', methods=['POST'])
def bulk_generate():
    if session.get('role') != 'master': return "Unauthorized", 403
    
    target_tenant = request.form.get('target_tenant')
    count = int(request.form.get('count', 1))
    
    for _ in range(count):
        database.generate_key(target_tenant, 30, 'days')
        
    flash(f"Generated {count} license keys for {target_tenant}")
    return redirect(url_for('master_clients'))

@app.route('/master/delete_license/<client_id>')
def delete_license(client_id):
    if session.get('role') != 'master': return "Unauthorized", 403
    database.delete_system_license(client_id)
    flash(f"Client {client_id} and all associated data purged.")
    return redirect(url_for('master_clients'))

@app.route('/webhook/<tenant_id>', methods=['POST'])
def webhook(tenant_id):
    update = request.get_json()
    if update:
        # Offload to engine in background to keep Telegram happy
        import threading
        threading.Thread(target=bot_engine.process_webhook, args=(tenant_id, update)).start()
    return "OK"

@app.route('/users')
def users_list():
    tenant_id = session.get('tenant_id')
    if not tenant_id: return redirect(url_for('login'))
    users = database.get_all_users(tenant_id)
    lic = database.get_system_license(tenant_id)
    return render_template('users.html', users=users, lic=lic)

@app.route('/edit_user', methods=['POST'])
def edit_user():
    tenant_id = session.get('tenant_id')
    if not tenant_id: return redirect(url_for('login'))
    chat_id = request.form.get('chat_id')
    expiry = request.form.get('expiry')
    database.update_user_expiry(tenant_id, chat_id, expiry)
    flash(f"User {chat_id} expiry updated.")
    return redirect(url_for('users_list'))

@app.route('/toggle_user/<chat_id>/<int:status>')
def toggle_user(chat_id, status):
    tenant_id = session.get('tenant_id')
    if not tenant_id: return redirect(url_for('login'))
    database.toggle_user_status(tenant_id, chat_id, status == 1)
    flash(f"User {chat_id} {'unbanned' if status == 1 else 'banned'}.")
    return redirect(url_for('users_list'))

@app.route('/delete_user/<chat_id>')
def delete_user_route(chat_id):
    tenant_id = session.get('tenant_id')
    if not tenant_id: return redirect(url_for('login'))
    database.delete_user(tenant_id, chat_id)
    flash(f"User {chat_id} deleted.")
    return redirect(url_for('users_list'))

@app.route('/licenses')
def licenses_list():
    tenant_id = session.get('tenant_id')
    if not tenant_id: return redirect(url_for('login'))
    keys = database.get_api_keys(tenant_id)
    lic = database.get_system_license(tenant_id)
    return render_template('licenses.html', keys=keys, lic=lic, now=database.datetime.now())

@app.route('/generate', methods=['POST'])
def generate_client_key():
    tenant_id = session.get('tenant_id')
    if not tenant_id: return redirect(url_for('login'))
    duration = int(request.form.get('duration', 30))
    unit = request.form.get('unit', 'days')
    key = database.generate_key(tenant_id, duration, unit)
    flash(f"Key generated: {key}")
    return redirect(request.referrer or url_for('dashboard'))

@app.route('/delete_key/<key>')
def delete_key_route(key):
    tenant_id = session.get('tenant_id')
    if not tenant_id: return redirect(url_for('login'))
    database.delete_api_key(tenant_id, key)
    flash(f"Key {key} deleted.")
    return redirect(url_for('licenses_list'))

@app.route('/broadcast', methods=['GET', 'POST'])
def tenant_broadcast():
    tenant_id = session.get('tenant_id')
    if not tenant_id: return redirect(url_for('login'))
    
    if request.method == 'POST':
        msg = request.form.get('broadcast_msg')
        if not msg:
            flash("Message cannot be empty")
            return redirect(url_for('tenant_broadcast'))

        # Fetch client info to get bot token
        lic = database.get_system_license(tenant_id)
        bot_token = lic.get('bot_token') if lic else None
        
        if not bot_token:
            flash("No bot token configured for this tenant.")
            return redirect(url_for('tenant_broadcast'))

        def dispatch():
            uids = database.get_all_active_chat_ids(tenant_id)
            for uid in uids:
                try:
                    bot_engine.send_message(bot_token, uid, msg)
                except: pass

        import threading
        threading.Thread(target=dispatch).start()
        flash("Broadcast initiated in background.")
        
    lic = database.get_system_license(tenant_id)
    return render_template('broadcast.html', lic=lic)

@app.route('/logs')
def logs_list():
    tenant_id = session.get('tenant_id')
    if not tenant_id: return redirect(url_for('login'))
    logs = database.get_all_usage_logs(tenant_id)
    lic = database.get_system_license(tenant_id)
    return render_template('logs.html', logs=logs, lic=lic)

if __name__ == '__main__':
    load_dotenv()
    app.run(host='127.0.0.1', port=5001, debug=True)
