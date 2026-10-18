from database import init_db, get_connection
from auth import hash_password

init_db()

username = input("New officer username: ")
password = input("New officer password: ")

conn = get_connection()
conn.execute(
    "INSERT INTO officers (username, hashed_password) VALUES (?, ?)",
    (username, hash_password(password)),
)
conn.commit()
conn.close()

print(f"Officer '{username}' created.")