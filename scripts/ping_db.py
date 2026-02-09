import asyncio
from app.db.client import Database

async def main():
    """Test the database connection."""
    try:
        await Database.init()
        is_available = await Database.ping()
        await Database.close()
        print("Database available:", is_available)
    except Exception as e:
        print("Error connecting to the database:", e)                                                                 
        await Database.close()
        raise e

if __name__ == "__main__":
    asyncio.run(main())