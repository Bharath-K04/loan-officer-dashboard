import sqlite3

src = sqlite3.connect("/tmp/local.db")
dst = sqlite3.connect("/data/loans.db")

print("In your local file:", src.execute("select username from officers").fetchall())

for username, hashed in src.execute("select username, hashed_password from officers"):
    dst.execute(
        "insert or ignore into officers (username, hashed_password) values (?, ?)",
        (username, hashed),
    )
dst.commit()

print("Now in the app:", dst.execute("select username from officers").fetchall())