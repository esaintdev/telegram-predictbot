import sqlite3

DB_PATH = "bot_database.db"

def fix_schema():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    print("Checking columns in 'users' table...")
    cursor.execute("PRAGMA table_info(users)")
    columns = [row[1] for row in cursor.fetchall()]
    
    needed_columns = [
        ('is_active', 'INTEGER DEFAULT 0'),
        ('expiry_date', 'TIMESTAMP'),
        ('api_key', 'TEXT')
    ]
    
    for col_name, col_type in needed_columns:
        if col_name not in columns:
            print(f"Adding column '{col_name}' to 'users' table...")
            cursor.execute(f"ALTER TABLE users ADD COLUMN {col_name} {col_type}")
    
    conn.commit()
    conn.close()
    print("Database schema fixed successfully.")

if __name__ == "__main__":
    fix_schema()
