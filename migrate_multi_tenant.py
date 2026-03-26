import sqlite3
import os

DB_PATH = "bot_database.db"

def migrate():
    if not os.path.exists(DB_PATH):
        print("Database not found, no migration needed.")
        return

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    print("Fetching existing tables...")
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
    tables = [r[0] for r in cursor.fetchall()]

    # 1. Migrate `users` table to have a composite primary key (chat_id, tenant_id)
    if 'users' in tables:
        print("Migrating users table...")
        cursor.execute("ALTER TABLE users RENAME TO old_users")
        cursor.execute('''
            CREATE TABLE users (
                chat_id INTEGER,
                tenant_id TEXT DEFAULT 'DEFAULT_CLIENT',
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
            INSERT INTO users (chat_id, username, first_name, last_seen, created_at, is_admin, is_active, expiry_date, api_key, referrer_id)
            SELECT chat_id, username, first_name, last_seen, created_at, is_admin, is_active, expiry_date, api_key, referrer_id FROM old_users
        ''')
        cursor.execute("DROP TABLE old_users")

    # 2. Add tenant_id to api_keys
    if 'api_keys' in tables:
        print("Adding tenant_id to api_keys...")
        try:
            cursor.execute("ALTER TABLE api_keys ADD COLUMN tenant_id TEXT DEFAULT 'DEFAULT_CLIENT'")
        except sqlite3.OperationalError: pass  # Already exists

    # 3. Add tenant_id to usage_logs
    if 'usage_logs' in tables:
        print("Adding tenant_id to usage_logs...")
        try:
            cursor.execute("ALTER TABLE usage_logs ADD COLUMN tenant_id TEXT DEFAULT 'DEFAULT_CLIENT'")
        except sqlite3.OperationalError: pass

    # 4. Migrate settings to have composite PK (key, tenant_id)
    if 'settings' in tables:
        print("Migrating settings table...")
        cursor.execute("ALTER TABLE settings RENAME TO old_settings")
        cursor.execute('''
            CREATE TABLE settings (
                key TEXT,
                tenant_id TEXT DEFAULT 'DEFAULT_CLIENT',
                value TEXT,
                PRIMARY KEY (key, tenant_id)
            )
        ''')
        cursor.execute('''
            INSERT INTO settings (key, value)
            SELECT key, value FROM old_settings
        ''')
        cursor.execute("DROP TABLE old_settings")

    # 5. Add Client Admin Logins to system_license
    if 'system_license' in tables:
        print("Adding admin_username and admin_password to system_license...")
        try:
            cursor.execute("ALTER TABLE system_license ADD COLUMN admin_username TEXT")
        except sqlite3.OperationalError: pass
        try:
            cursor.execute("ALTER TABLE system_license ADD COLUMN admin_password TEXT") # Hashed
        except sqlite3.OperationalError: pass

    conn.commit()
    conn.close()
    print("Migration successful!")

if __name__ == '__main__':
    migrate()
