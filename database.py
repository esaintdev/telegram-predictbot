import sqlite3
import os
from datetime import datetime, timedelta

# Use absolute path for robustness in SaaS environment
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "bot_database.db")
DEBUG_LOG = os.path.join(BASE_DIR, "saas_debug.log")

def log_debug(msg):
    with open(DEBUG_LOG, "a") as f:
        f.write(f"[{datetime.now()}] {msg}\n")

def init_db():
    try:
        log_debug("Starting init_db...")
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        
        # User stats table (Migrated to Multi-Tenant)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS users (
                chat_id INTEGER,
                tenant_id TEXT,
                username TEXT,
                first_name TEXT,
                last_seen TIMESTAMP,
                created_at TIMESTAMP,
                is_admin INTEGER DEFAULT 0,
                is_active INTEGER DEFAULT 0,
                expiry_date TIMESTAMP,
                api_key TEXT,
                referrer_id INTEGER,
                PRIMARY KEY (chat_id, tenant_id)
            )
        ''')
        
        # API Keys table (Migrated to Multi-Tenant)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS api_keys (
                tenant_id TEXT,
                key TEXT,
                duration INTEGER,
                duration_unit TEXT,
                is_used INTEGER DEFAULT 0,
                used_by_chat_id INTEGER,
                created_at TIMESTAMP,
                PRIMARY KEY (tenant_id, key)
            )
        ''')
        
        # Usage logs (Migrated to Multi-Tenant)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS usage_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tenant_id TEXT,
                chat_id INTEGER,
                command TEXT,
                timestamp TIMESTAMP
            )
        ''')

        # Global system license table (Multi-Tenant Hub)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS system_license (
                client_id TEXT PRIMARY KEY,
                license_key TEXT,
                authorized_domain TEXT,
                authorized_ip TEXT,
                expiry_date TIMESTAMP,
                is_active INTEGER DEFAULT 1,
                last_check TIMESTAMP
            )
        ''')

        # Client-specific settings table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS settings (
                tenant_id TEXT,
                key TEXT,
                value TEXT,
                PRIMARY KEY (tenant_id, key)
            )
        ''')

        # Create a default client for legacy support / testing
        cursor.execute('SELECT COUNT(*) FROM system_license')
        if cursor.fetchone()[0] == 0:
            from datetime import timedelta
            expiry = (datetime.now() + timedelta(days=365)).strftime("%Y-%m-%d %H:%M:%S")
            cursor.execute('''
                INSERT INTO system_license (client_id, license_key, authorized_domain, expiry_date, is_active)
                VALUES (?, ?, ?, ?, ?)
            ''', ('DEFAULT_CLIENT', 'DEV-MASTER-1234', 'localhost', expiry, 1))
        
        # Auto-migration for new schema columns
        alter_columns_license = [
            ('bot_token', 'TEXT'),
            ('rapidapi_key', 'TEXT'),
            ('bot_nickname', 'TEXT'),
            ('support_link', 'TEXT'),
            ('billing_amount', 'TEXT'),
            ('next_billing_date', 'TIMESTAMP'),
            ('admin_username', 'TEXT'),
            ('admin_password', 'TEXT'),
            ('logo_url', 'TEXT')
        ]
        for col_name, col_type in alter_columns_license:
            try:
                cursor.execute(f'ALTER TABLE system_license ADD COLUMN {col_name} {col_type}')
            except sqlite3.OperationalError: pass
            
        alter_columns_users = [
            ('tenant_id', 'TEXT'),
            ('is_active', 'INTEGER DEFAULT 1'), # Default 1 for legacy users
            ('expiry_date', 'TIMESTAMP')
        ]
        for col_name, col_type in alter_columns_users:
            try:
                cursor.execute(f'ALTER TABLE users ADD COLUMN {col_name} {col_type}')
            except sqlite3.OperationalError: pass

        alter_columns_logs = [('tenant_id', 'TEXT')]
        for col_name, col_type in alter_columns_logs:
            try:
                cursor.execute(f'ALTER TABLE usage_logs ADD COLUMN {col_name} {col_type}')
            except sqlite3.OperationalError: pass

        cursor.execute("PRAGMA table_info(settings)")
        cols_info = cursor.fetchall()
        has_tenant = any(c[1] == 'tenant_id' for c in cols_info)
        pk_cols = [c[1] for c in cols_info if c[5] > 0]
        
        if not has_tenant or 'tenant_id' not in pk_cols:
            log_debug("Migrating settings table to multi-tenancy...")
            cursor.execute("ALTER TABLE settings RENAME TO old_settings")
            cursor.execute('''
                CREATE TABLE settings (
                    tenant_id TEXT,
                    key TEXT,
                    value TEXT,
                    PRIMARY KEY (tenant_id, key)
                )
            ''')
            # Check if tenant_id column existed in old_settings
            if has_tenant:
                cursor.execute('''
                    INSERT INTO settings (tenant_id, key, value)
                    SELECT COALESCE(tenant_id, 'DEFAULT_CLIENT'), key, value FROM old_settings
                ''')
            else:
                cursor.execute('''
                    INSERT INTO settings (tenant_id, key, value)
                    SELECT 'DEFAULT_CLIENT', key, value FROM old_settings
                ''')
            cursor.execute("DROP TABLE old_settings")

        # Backfill DEFAULT_CLIENT for legacy data
        cursor.execute("UPDATE users SET tenant_id = 'DEFAULT_CLIENT' WHERE tenant_id IS NULL")
        cursor.execute("UPDATE api_keys SET tenant_id = 'DEFAULT_CLIENT' WHERE tenant_id IS NULL")
        cursor.execute("UPDATE usage_logs SET tenant_id = 'DEFAULT_CLIENT' WHERE tenant_id IS NULL")

        # Check if users table needs primary key migration
        cursor.execute("PRAGMA table_info(users)")
        cols_info = cursor.fetchall()
        pk_cols = [c[1] for c in cols_info if c[5] > 0]
        if 'chat_id' in pk_cols and 'tenant_id' not in pk_cols:
            log_debug("Migrating users table to composite primary key...")
            cursor.execute("ALTER TABLE users RENAME TO old_users")
            cursor.execute('''
                CREATE TABLE users (
                    chat_id INTEGER,
                    tenant_id TEXT,
                    username TEXT,
                    first_name TEXT,
                    last_seen TIMESTAMP,
                    created_at TIMESTAMP,
                    is_admin INTEGER DEFAULT 0,
                    is_active INTEGER DEFAULT 0,
                    expiry_date TIMESTAMP,
                    api_key TEXT,
                    referrer_id INTEGER,
                    PRIMARY KEY (chat_id, tenant_id)
                )
            ''')
            cursor.execute('''
                INSERT INTO users (chat_id, tenant_id, username, first_name, last_seen, created_at, is_admin, is_active, expiry_date, api_key, referrer_id)
                SELECT chat_id, COALESCE(tenant_id, 'DEFAULT_CLIENT'), username, first_name, last_seen, created_at, is_admin, is_active, expiry_date, api_key, referrer_id FROM old_users
            ''')
            cursor.execute("DROP TABLE old_users")

        conn.commit()
        log_debug("init_db completed successfully")
    except Exception as e:
        import traceback
        log_debug(f"CRITICAL ERROR IN init_db: {str(e)}")
        log_debug(traceback.format_exc())
    finally:
        if 'conn' in locals():
            conn.close()

# Ensure database is initialized on import
init_db()

def get_setting(tenant_id, key, default=None):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('SELECT value FROM settings WHERE tenant_id = ? AND key = ?', (tenant_id, key))
    row = cursor.fetchone()
    conn.close()
    return row[0] if row else default

def set_setting(tenant_id, key, value):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('INSERT OR REPLACE INTO settings (tenant_id, key, value) VALUES (?, ?, ?)', (tenant_id, key, str(value)))
    conn.commit()
    conn.close()

def save_user(tenant_id, chat_id, username, first_name, referrer_id=None):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    now = datetime.now()
    
    cursor.execute('SELECT chat_id FROM users WHERE tenant_id = ? AND chat_id = ?', (tenant_id, chat_id))
    if not cursor.fetchone():
        cursor.execute('''
            INSERT INTO users (tenant_id, chat_id, username, first_name, last_seen, created_at, referrer_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (tenant_id, chat_id, username, first_name, now, now, referrer_id))
    else:
        cursor.execute('''
            UPDATE users SET
                username = ?,
                first_name = ?,
                last_seen = ?
            WHERE tenant_id = ? AND chat_id = ?
        ''', (username, first_name, now, tenant_id, chat_id))
    
    conn.commit()
    conn.close()

def log_command(tenant_id, chat_id, command):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('INSERT INTO usage_logs (tenant_id, chat_id, command, timestamp) VALUES (?, ?, ?, ?)',
                   (tenant_id, chat_id, command, datetime.now()))
    conn.commit()
    conn.close()

def generate_key(tenant_id, duration, unit='days'):
    import secrets
    import string
    key = ''.join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(12))
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('INSERT INTO api_keys (tenant_id, key, duration, duration_unit, created_at) VALUES (?, ?, ?, ?, ?)',
                   (tenant_id, key, duration, unit, datetime.now()))
    conn.commit()
    conn.close()
    return key

def activate_user(tenant_id, chat_id, key):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    # Check if key exists
    cursor.execute('SELECT duration, duration_unit, is_used FROM api_keys WHERE tenant_id = ? AND key = ?', (tenant_id, key))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return False, "Invalid key."
    
    duration, unit, is_used = row
    if is_used:
        conn.close()
        return False, "Key already used."
    
    from datetime import timedelta
    if unit == 'minutes':
        expiry = datetime.now() + timedelta(minutes=duration)
    else:
        expiry = datetime.now() + timedelta(days=duration)
    
    # Update user
    cursor.execute('''
        UPDATE users SET is_active = 1, expiry_date = ?, api_key = ?
        WHERE tenant_id = ? AND chat_id = ?
    ''', (expiry, key, tenant_id, chat_id))
    
    # Mark key as used
    cursor.execute('UPDATE api_keys SET is_used = 1, used_by_chat_id = ? WHERE tenant_id = ? AND key = ?', (chat_id, tenant_id, key))
    
    # REFERRAL REWARD LOGIC
    cursor.execute('SELECT referrer_id FROM users WHERE tenant_id = ? AND chat_id = ?', (tenant_id, chat_id))
    ref_row = cursor.fetchone()
    ref_bonus_msg = ""
    
    if ref_row and ref_row[0]:
        rid = ref_row[0]
        # Give 7 days to referrer
        cursor.execute('SELECT expiry_date, is_active FROM users WHERE tenant_id = ? AND chat_id = ?', (tenant_id, rid))
        referrer_data = cursor.fetchone()
        
        if referrer_data:
            ref_expiry, ref_active = referrer_data
            ref_now = datetime.now()
            
            if ref_active and ref_expiry:
                try:
                    current_expiry = datetime.strptime(ref_expiry, "%Y-%m-%d %H:%M:%S.%f")
                except:
                    current_expiry = datetime.strptime(ref_expiry, "%Y-%m-%d %H:%M:%S")
                new_ref_expiry = current_expiry + timedelta(days=7)
            else:
                new_ref_expiry = ref_now + timedelta(days=7)
            
            cursor.execute('UPDATE users SET is_active = 1, expiry_date = ? WHERE tenant_id = ? AND chat_id = ?', 
                           (new_ref_expiry.strftime("%Y-%m-%d %H:%M:%S"), tenant_id, rid))
            ref_bonus_msg = f"\n\n🎁 Your referrer has also been rewarded with 7 free days!"

    conn.commit()
    conn.close()
    return True, f"Success! Your subscription is now active for {duration} {unit}.{ref_bonus_msg}"

def get_user_status(tenant_id, chat_id):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('SELECT is_active, expiry_date FROM users WHERE tenant_id = ? AND chat_id = ?', (tenant_id, chat_id))
    row = cursor.fetchone()
    conn.close()
    if not row: return False, None
    
    is_active, expiry = row
    if is_active and expiry:
        # Check if actually expired
        try:
            exp_date = datetime.strptime(expiry, "%Y-%m-%d %H:%M:%S.%f")
        except:
            exp_date = datetime.strptime(expiry, "%Y-%m-%d %H:%M:%S")
            
        if datetime.now() > exp_date:
            return False, expiry
    return is_active, expiry

def toggle_user_status(tenant_id, chat_id, active):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    if active:
        # Give 30 days if activating
        now = datetime.now()
        cursor.execute('SELECT expiry_date FROM users WHERE tenant_id = ? AND chat_id = ?', (tenant_id, chat_id))
        row = cursor.fetchone()
        
        should_update_expiry = False
        if not row or not row[0]:
            should_update_expiry = True
        else:
            try:
                # Try both formats we store
                try:
                    expiry_dt = datetime.strptime(row[0], "%Y-%m-%d %H:%M:%S.%f")
                except:
                    expiry_dt = datetime.strptime(row[0], "%Y-%m-%d %H:%M:%S")
                
                if now > expiry_dt:
                    should_update_expiry = True
            except:
                should_update_expiry = True
        
        if should_update_expiry:
            from datetime import timedelta
            new_expiry = now + timedelta(days=30)
            cursor.execute('UPDATE users SET is_active = 1, expiry_date = ? WHERE tenant_id = ? AND chat_id = ?', 
                           (new_expiry.strftime("%Y-%m-%d %H:%M:%S"), tenant_id, chat_id))
        else:
            cursor.execute('UPDATE users SET is_active = 1 WHERE tenant_id = ? AND chat_id = ?', (tenant_id, chat_id))
    else:
        cursor.execute('UPDATE users SET is_active = 0 WHERE tenant_id = ? AND chat_id = ?', (tenant_id, chat_id))
        
    conn.commit()
    conn.close()

def delete_user(tenant_id, chat_id):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('DELETE FROM users WHERE tenant_id = ? AND chat_id = ?', (tenant_id, chat_id))
    conn.commit()
    conn.close()

def update_user_expiry(tenant_id, chat_id, expiry_str):
    """Manually set an expiry date for a user."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('UPDATE users SET expiry_date = ?, is_active = 1 WHERE tenant_id = ? AND chat_id = ?', (expiry_str, tenant_id, chat_id))
    conn.commit()
    conn.close()

def get_all_active_chat_ids(tenant_id):
    """Get all users who have an active subscription."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('SELECT chat_id FROM users WHERE tenant_id = ? AND is_active = 1', (tenant_id,))
    ids = [row[0] for row in cursor.fetchall()]
    conn.close()
    return ids

def get_daily_stats(tenant_id):
    """Get command counts for the last 7 days."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        SELECT date(timestamp), COUNT(*) 
        FROM usage_logs 
        WHERE tenant_id = ? AND timestamp > date('now', '-7 days')
        GROUP BY date(timestamp)
        ORDER BY date(timestamp) ASC
    ''', (tenant_id,))
    stats = cursor.fetchall()
    conn.close()
    return stats

def get_stats(tenant_id):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    cursor.execute('SELECT COUNT(*) FROM users WHERE tenant_id = ?', (tenant_id,))
    total_users = cursor.fetchone()[0]
    
    cursor.execute('SELECT COUNT(*) FROM usage_logs WHERE tenant_id = ?', (tenant_id,))
    total_commands = cursor.fetchone()[0]
    
    cursor.execute('SELECT COUNT(*) FROM api_keys WHERE tenant_id = ? AND is_used = 0', (tenant_id,))
    unused_keys = cursor.fetchone()[0]
    
    conn.close()
    return total_users, total_commands, unused_keys

def get_system_license(client_id='DEFAULT_CLIENT'):
    """Returns the global software license status for a specific client."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('SELECT client_id, license_key, authorized_domain, authorized_ip, expiry_date, is_active, last_check, bot_token, rapidapi_key, bot_nickname, support_link, billing_amount, next_billing_date, admin_username, admin_password, logo_url FROM system_license WHERE client_id = ?', (client_id,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    
    return {
        'client_id': row[0],
        'license_key': row[1],
        'authorized_domain': row[2],
        'authorized_ip': row[3],
        'expiry_date': row[4],
        'is_active': row[5],
        'last_check': row[6],
        'bot_token': row[7],
        'rapidapi_key': row[8],
        'bot_nickname': row[9],
        'support_link': row[10],
        'billing_amount': row[11],
        'next_billing_date': row[12],
        'admin_username': row[13],
        'admin_password': row[14],
        'logo_url': row[15]
    }

def get_all_system_licenses():
    """Returns a list of all client licenses in the system."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('SELECT client_id, license_key, authorized_domain, authorized_ip, expiry_date, is_active, last_check, bot_token, rapidapi_key, bot_nickname, support_link, billing_amount, next_billing_date, admin_username, admin_password, logo_url FROM system_license')
    rows = cursor.fetchall()
    conn.close()
    return rows

def add_system_license(client_id, license_key, domain, expiry, bot_token=None, rapidapi_key=None, bot_nickname=None, support_link=None, billing_amount=None, next_billing_date=None, admin_username=None, admin_password=None, logo_url=None):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO system_license (client_id, license_key, authorized_domain, expiry_date, is_active, bot_token, rapidapi_key, bot_nickname, support_link, billing_amount, next_billing_date, admin_username, admin_password, logo_url)
        VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (client_id, license_key, domain, expiry, bot_token, rapidapi_key, bot_nickname, support_link, billing_amount, next_billing_date, admin_username, admin_password, logo_url))
    conn.commit()
    conn.close()

def update_system_license(client_id, domain, expiry_date, is_active, bot_token=None, rapidapi_key=None, bot_nickname=None, support_link=None, billing_amount=None, next_billing_date=None, admin_username=None, admin_password=None, logo_url=None):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        UPDATE system_license 
        SET authorized_domain = ?, expiry_date = ?, is_active = ?, bot_token = ?, rapidapi_key = ?, bot_nickname = ?, support_link = ?, billing_amount = ?, next_billing_date = ?, admin_username = COALESCE(?, admin_username), admin_password = COALESCE(?, admin_password), logo_url = ?
        WHERE client_id = ?
    ''', (domain, expiry_date, is_active, bot_token, rapidapi_key, bot_nickname, support_link, billing_amount, next_billing_date, admin_username, admin_password, logo_url, client_id))
    conn.commit()
    conn.close()

def delete_system_license(client_id):
    """Permanently delete a client and all associated data."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('DELETE FROM system_license WHERE client_id = ?', (client_id,))
    cursor.execute('DELETE FROM users WHERE tenant_id = ?', (client_id,))
    cursor.execute('DELETE FROM api_keys WHERE tenant_id = ?', (client_id,))
    cursor.execute('DELETE FROM usage_logs WHERE tenant_id = ?', (client_id,))
    cursor.execute('DELETE FROM settings WHERE tenant_id = ?', (client_id,))
    conn.commit()
    conn.close()

def is_software_licensed(client_id='DEFAULT_CLIENT'):
    """Master kill-switch check for the entire application (Bot + Admin)."""
    lic = get_system_license(client_id)
    if not lic:
        return False, "NO_LICENSE_FOUND"
    
    if not lic['is_active']:
        return False, "SUSPENDED"
    
    if not lic['expiry_date']:
        return True, "TENURE_FREE"
        
    try:
        exp_date = datetime.strptime(lic['expiry_date'], "%Y-%m-%d %H:%M:%S")
        if datetime.now() > exp_date:
            return False, "EXPIRED"
    except:
        pass
        
    return True, "ACTIVE"

# ALIASES for backward compatibility with bot_engine.py
def log_user(tenant_id, chat_id, username, first_name, referrer_id=None):
    return save_user(tenant_id, chat_id, username, first_name, referrer_id)

def is_user_active(tenant_id, chat_id):
    active, _ = get_user_status(tenant_id, chat_id)
    return active

def get_api_keys(tenant_id):
    """Fetch all API keys for a tenant, joined with user info if used."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    # Return: key, duration, is_used, used_by_chat_id, expiry_date, duration_unit, created_at, first_name, username
    cursor.execute('''
        SELECT 
            ak.key, ak.duration, ak.is_used, ak.used_by_chat_id, u.expiry_date, ak.duration_unit, ak.created_at, u.first_name, u.username 
        FROM api_keys ak
        LEFT JOIN users u ON ak.used_by_chat_id = u.chat_id AND ak.tenant_id = u.tenant_id
        WHERE ak.tenant_id = ?
        ORDER BY ak.created_at DESC
        LIMIT 50
    ''', (tenant_id,))
    rows = cursor.fetchall()
    conn.close()
    return rows

def get_all_users(tenant_id):
    """Fetch all users for a specific tenant."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    # Aligning with users.html expecting: 0:chat_id, 1:username, 2:first_name, 6:is_active, 7:expiry_date
    cursor.execute('''
        SELECT chat_id, username, first_name, last_seen, created_at, is_admin, is_active, expiry_date 
        FROM users WHERE tenant_id = ?
        ORDER BY last_seen DESC
    ''', (tenant_id,))
    rows = cursor.fetchall()
    conn.close()
    return rows

def get_all_usage_logs(tenant_id):
    """Fetch all usage logs for a specific tenant, joined with user info."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    # Aligning with logs.html expecting: 0:chat_id, 1:username, 2:command, 3:timestamp
    cursor.execute('''
        SELECT ul.chat_id, u.username, ul.command, ul.timestamp 
        FROM usage_logs ul 
        LEFT JOIN users u ON ul.chat_id = u.chat_id AND ul.tenant_id = u.tenant_id 
        WHERE ul.tenant_id = ? 
        ORDER BY ul.timestamp DESC 
        LIMIT 100
    ''', (tenant_id,))
    rows = cursor.fetchall()
    conn.close()
    return rows

def delete_api_key(tenant_id, key):
    """Permanently delete an API key."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('DELETE FROM api_keys WHERE tenant_id = ? AND key = ?', (tenant_id, key))
    conn.commit()
    conn.close()

if __name__ == "__main__":
    init_db()
