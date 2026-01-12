# Agent Instructions for Market Analysis System

This file contains instructions for AI agents (including Ralph) working on this codebase.

## Critical Security Rules

### API Keys and Secrets

**NEVER hardcode API keys, passwords, or secrets in any file.**

Always follow these rules:

1. **Environment Variables Only**: All API keys must be loaded from environment variables via `config/settings.py`

2. **Usage Pattern**:
   ```python
   from config.settings import get_settings

   settings = get_settings()
   api_key = settings.alpha_vantage_api_key  # Loaded from ALPHA_VANTAGE_API_KEY env var
   ```

3. **Required Environment Variables**:
   - `ALPHA_VANTAGE_API_KEY` - Stock price data
   - `FRED_API_KEY` - Economic indicators
   - `NEWS_API_KEY` - News articles
   - `JWT_SECRET_KEY` - Authentication (change in production)
   - `DATABASE_URL` - PostgreSQL connection string

4. **Never Commit**:
   - `.env` files (already in .gitignore)
   - Actual API key values
   - Credentials or tokens
   - Private keys (*.pem, *.key)

5. **Testing with API Keys**: When writing tests that need API keys, use mocking:
   ```python
   from unittest.mock import patch

   @patch.dict(os.environ, {"ALPHA_VANTAGE_API_KEY": "test_key"})
   def test_something():
       ...
   ```

## Project Patterns

### Data Ingestion Clients

All data source clients should:
1. Accept API key from `config/settings.py`, not as parameter
2. Handle rate limiting with exponential backoff
3. Implement proper error handling
4. Return pandas DataFrames for consistency

Example pattern:
```python
from config.settings import get_settings

class AlphaVantageClient:
    def __init__(self):
        settings = get_settings()
        self.api_key = settings.alpha_vantage_api_key
        if not self.api_key:
            raise ValueError("ALPHA_VANTAGE_API_KEY not configured")
```

### Database Models

- Use SQLAlchemy 2.0 async patterns
- All models inherit from `src/database/base.py`
- Use Alembic for migrations
- TimescaleDB hypertables for time-series data

### API Endpoints

- FastAPI with Pydantic models
- Async handlers
- Proper error handling with HTTPException
- Authentication via JWT tokens

### Frontend

- React + TypeScript + Vite
- Tailwind CSS for styling
- API client in `frontend/src/api/client.ts`
- Use dev-browser skill for UI verification

## File Locations

| Component | Location |
|-----------|----------|
| Settings | `config/settings.py` |
| API Routes | `src/api/routes/` |
| DB Models | `src/database/` and `src/models/` |
| Data Clients | `src/data_ingestion/` |
| Analysis | `src/analysis/` |
| ML Models | `src/ml/models/` |
| Tests | `tests/unit/` and `tests/integration/` |

## Common Gotchas

1. **TimescaleDB**: Run `CREATE EXTENSION IF NOT EXISTS timescaledb;` before creating hypertables
2. **Async SQLAlchemy**: Use `async with` for sessions
3. **Rate Limits**: Alpha Vantage free tier = 5 calls/min
4. **CORS**: Frontend runs on port 5173 (Vite default)
