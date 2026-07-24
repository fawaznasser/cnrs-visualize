import asyncio

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from app.redis_utils import get_async_redis, updates_channel
from app.routers import analytics, auth, catalog, google_flood, identify, jobs, metrics, products, risico

app = FastAPI(title="Climate + Flood Data API", version="0.2.0")

# Wide-open CORS for local dev; tighten in prod.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.websocket("/ws/updates")
async def websocket_updates(websocket: WebSocket):
    await websocket.accept()
    redis_client = get_async_redis()
    pubsub = redis_client.pubsub()
    channel = updates_channel()
    await pubsub.subscribe(channel)

    try:
        while True:
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            if message and message.get("type") == "message":
                await websocket.send_text(message.get("data"))
            await asyncio.sleep(0.1)
    except WebSocketDisconnect:
        pass
    finally:
        await pubsub.unsubscribe(channel)
        await pubsub.close()
        await redis_client.close()


app.include_router(catalog.router)
app.include_router(identify.router)
app.include_router(analytics.router)
app.include_router(jobs.router)
app.include_router(auth.router)
app.include_router(metrics.router)
app.include_router(google_flood.router)
app.include_router(products.router)
app.include_router(risico.router)
