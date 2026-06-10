import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, status, Depends
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv
import psycopg2
from psycopg2 import pool

load_dotenv()

# ==========================================
# DATABASE CONNECTION POOLING
# ==========================================
try:
    db_pool = psycopg2.pool.SimpleConnectionPool(
        minconn=1,
        maxconn=20,  # Adjust based on your Supabase tier limits
        dsn=os.getenv("DATABASE_URL")
    )
    print("Database connection pool initialized successfully.")
except Exception as e:
    print(f"Error initializing database pool: {e}")
    db_pool = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Handles application startup and shutdown events cleanly.
    Replaces the deprecated @app.on_event system.
    """
    # Everything before 'yield' runs on STARTUP
    print("Backend application starting up...")
    yield
    # Everything after 'yield' runs on SHUTDOWN
    if db_pool:
        db_pool.closeall()
        print("Database connection pool closed cleanly.")


# Initialize FastAPI with the lifespan handler
app = FastAPI(lifespan=lifespan)

# ==========================================
# CORS MIDDLEWARE
# ==========================================
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_db():
    """
    FastAPI Dependency that yields a connection from the pool.
    Guarantees cleanup and connection return even if exceptions happen.
    """
    if not db_pool:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, 
            detail="Database pool not initialized"
        )
    
    conn = db_pool.getconn()
    try:
        yield conn
    except Exception as e:
        conn.rollback()  # Automatically rollback on errors
        raise e
    finally:
        db_pool.putconn(conn)  # ALWAYS return connection back to the pool


# ==========================================
# ENDPOINTS
# ==========================================

@app.get("/")
async def home():
    return {"message": "Supabase backend running optimally with Async Connection Pooling"}


@app.post("/session/start")
async def start_session(data: dict, db=Depends(get_db)):
    if "token" not in data:
        raise HTTPException(status_code=400, detail="Missing token")

    with db.cursor() as cursor:
        cursor.execute("""
            INSERT INTO sessions (token, start_time)
            VALUES (%s, NOW())
        """, (data["token"],))
        db.commit()
            
    return {"status": "started"}


@app.post("/session/end")
async def end_session(data: dict, db=Depends(get_db)):
    if "token" not in data:
        raise HTTPException(status_code=400, detail="Missing token")

    with db.cursor() as cursor:
        cursor.execute("""
            UPDATE sessions
            SET end_time = NOW(),
                duration_seconds = EXTRACT(EPOCH FROM (NOW() - start_time))
            WHERE token=%s AND end_time IS NULL
        """, (data["token"],))
        db.commit()

    return {"status": "ended"}


@app.post("/track/location")
async def track_location(data: dict, db=Depends(get_db)):
    try:
        token = data["token"]
        lat = data["lat"]
        lng = data["lng"]
    except KeyError as e:
        raise HTTPException(status_code=400, detail=f"Missing field: {e.args[0]}")

    with db.cursor() as cursor:
        cursor.execute("""
            INSERT INTO location_logs (token, lat, lng, accuracy)
            VALUES (%s, %s, %s, %s)
        """, (token, lat, lng, data.get("accuracy", 0)))
        db.commit()

    return {"ok": True}


@app.post("/track/scroll")
async def track_scroll(data: dict, db=Depends(get_db)):
    try:
        token = data["token"]
        scroll = data["scroll"]
    except KeyError as e:
        raise HTTPException(status_code=400, detail=f"Missing field: {e.args[0]}")

    with db.cursor() as cursor:
        cursor.execute("""
            INSERT INTO scroll_logs (token, scroll_percent)
            VALUES (%s, %s)
        """, (token, scroll))
        db.commit()

    return {"ok": True}


@app.get("/analytics/{token}")
async def analytics(token: str, db=Depends(get_db)):
    with db.cursor() as cursor:
        # Get session
        cursor.execute("SELECT * FROM sessions WHERE token=%s", (token,))
        session = cursor.fetchone()

        # Get movement count
        cursor.execute("SELECT COUNT(*) FROM location_logs WHERE token=%s", (token,))
        moves = cursor.fetchone()

        # Get max scroll
        cursor.execute("SELECT MAX(scroll_percent) FROM scroll_logs WHERE token=%s", (token,))
        scroll = cursor.fetchone()

    return {
        "session": session,
        "movement_points": moves[0] if moves else 0,
        "max_scroll": scroll[0] if scroll else 0
    }


@app.get("/export/{token}")
async def export(token: str, db=Depends(get_db)):
    with db.cursor() as cursor:
        cursor.execute("SELECT * FROM location_logs WHERE token=%s", (token,))
        locations = cursor.fetchall()

        cursor.execute("SELECT * FROM scroll_logs WHERE token=%s", (token,))
        scrolls = cursor.fetchall()

    return {
        "locations": locations,
        "scrolls": scrolls
    }