## Live logging demo

Start Redis, install the package, then run:

```bash
redis-server
uv run uvicorn live_logging.main:app --reload
```

Open <http://localhost:8000>. Each `/do-something` request gets a UUID run ID. Structlog writes JSON logs to stdout and Redis (`live-logging:run:<run_id>`); the plain browser UI polls `/logs/{run_id}` and displays those Redis logs.

### Docker Compose

```bash
docker compose up --build
```

Open <http://localhost:8000>. Stop the services with:

```bash
docker compose down
```
