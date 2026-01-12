# Market Analysis System

A comprehensive stock market analysis and prediction system that integrates financial data, geopolitical events, market sentiment, and macroeconomic indicators to generate probabilistic predictions about stock performance.

## Features

- **Technical Analysis**: SMA, EMA, RSI, MACD, Bollinger Bands, and more
- **Fundamental Analysis**: P/E, P/B, ROE, growth metrics, valuation
- **Sentiment Analysis**: News and social media sentiment scoring
- **ML Predictions**: XGBoost-based predictions with confidence intervals
- **Probability Distributions**: Outcome probabilities for risk assessment

## Project Structure

```
market-analysis-system/
├── src/
│   ├── api/routes/        # FastAPI endpoints
│   ├── analysis/          # Technical, fundamental, sentiment analysis
│   ├── data_ingestion/    # Data source clients (Alpha Vantage, FRED, etc.)
│   ├── ml/models/         # ML prediction models
│   ├── database/          # SQLAlchemy models and connections
│   ├── auth/              # Authentication
│   ├── core/              # Logging, config
│   └── jobs/              # Scheduled tasks
├── tests/
├── frontend/              # React frontend
├── config/
└── prd.json               # Product requirements (Ralph loop format)
```

## Prerequisites

- Python 3.11+
- Docker & Docker Compose
- Node.js 18+ (for frontend)

## Quick Start

1. **Clone and setup**
   ```bash
   git clone https://github.com/rruizcor/market-analysis-system.git
   cd market-analysis-system
   cp .env.example .env
   # Edit .env with your API keys
   ```

2. **Start database**
   ```bash
   docker-compose up -d db
   ```

3. **Install dependencies**
   ```bash
   python -m venv venv
   source venv/bin/activate
   pip install -e ".[dev]"
   ```

4. **Run migrations**
   ```bash
   alembic upgrade head
   ```

5. **Start the server**
   ```bash
   uvicorn src.main:app --reload
   ```

## API Keys Required

- [Alpha Vantage](https://www.alphavantage.co/support/#api-key) - Stock prices
- [FRED](https://fred.stlouisfed.org/docs/api/api_key.html) - Economic data
- [NewsAPI](https://newsapi.org/) - News articles

## Development

```bash
# Run tests
pytest

# Type checking
mypy src/

# Linting
ruff check src/
```

## License

MIT
