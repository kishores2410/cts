"""Start the Connect Test Studio backend server."""

import sys
import asyncio
import uvicorn

# Suppress harmless Windows asyncio errors
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

if __name__ == "__main__":
    uvicorn.run("app.main:app", host="127.0.0.1", port=8080, reload=False)
