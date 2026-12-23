from workers import Response, WorkerEntrypoint, asgi

from app.database import worker_env
from app.main import app
from validation_page import validation_page


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        if self.env.VALIDATION_ONLY == "true" and request.method == "GET" and request.url.rstrip("/").endswith("/__validation"):
            return validation_page(self.env.SUPABASE_URL, self.env.SUPABASE_PUBLISHABLE_KEY)
        if self.env.VALIDATION_ONLY == "true" and request.method not in {"GET", "HEAD", "OPTIONS"}:
            return Response("Read-only validation deployment", status=405)
        context = worker_env.set(self.env)
        try:
            return await asgi.fetch(app, request, self.env)
        finally:
            worker_env.reset(context)
