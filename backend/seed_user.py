from passlib.context import CryptContext
from sqlalchemy import text
from core.database import SessionLocal, engine, Base
from core.models import User

# Configure the password hashing algorithm
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

def seed_admin():
    print("Resetting the users table to apply the latest schema...")
    with engine.connect() as conn:
        conn.execute(text("DROP TABLE IF EXISTS users CASCADE;"))
        conn.commit()

    print("Recreating database tables...")
    Base.metadata.create_all(bind=engine)

    db = SessionLocal()
    try:
        email = "admin@egov.local"
        
        # Hash the password and create the user
        hashed_pw = pwd_context.hash("securepassword123")
        admin_user = User(email=email, hashed_password=hashed_pw, name="System Admin")
        
        db.add(admin_user)
        db.commit()
        print(f"✅ Admin user created successfully!")
        print(f"Email: {email}")
        print(f"Password: securepassword123")
    except Exception as e:
        print(f"Error seeding user: {e}")
    finally:
        db.close()

if __name__ == "__main__":
    seed_admin()