# Auto Trafficker (Switchboard Demo)

An LLM-powered advertising campaign trafficking automation system that streamlines the process of setting up digital advertising campaigns across multiple platforms (DV360, Meta, Google Ads, CM360, TTD, and Linear TV).

## Features

- **AI-Powered Resolution**: Uses OpenAI GPT-4o-mini to interpret natural language campaign briefs
- **Multi-Channel Support**: Generate trafficking blueprints for 6+ advertising platforms
- **Automated Validation**: Built-in checks for budget alignment, naming conventions, and optimization settings
- **Export Capabilities**: Generate platform-ready JSON and CSV files for campaign trafficking
- **Real-time UI**: Interactive web interface with loading states and comprehensive error handling

## Architecture

- **Backend**: Python FastAPI with async support
- **Frontend**: Vanilla JavaScript with Tailwind CSS
- **AI Integration**: OpenAI API for campaign specification resolution
- **Storage**: In-memory (no database required)

## Prerequisites

- **Python 3.11+**
- **OpenAI API Key** ([Get one here](https://platform.openai.com/api-keys))
- **pip** (Python package manager)

## Quick Start

### 1. Clone and Navigate

```bash
cd Trafficker
```

### 2. Set Up Environment

**Create virtual environment:**
```bash
python -m venv .venv
```

**Activate virtual environment:**
- Windows: `.venv\Scripts\activate`
- macOS/Linux: `source .venv/bin/activate`

### 3. Install Dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure Environment Variables

**Copy the example environment file:**
```bash
cp .env.example .env
```

**Edit `.env` and add your OpenAI API key:**
```env
OPENAI_API_KEY=sk-proj-your-actual-api-key-here
```

⚠️ **SECURITY WARNING**: Never commit your `.env` file to version control. The `.gitignore` file is configured to exclude it.

### 5. Run the Application

```bash
uvicorn backend.main:app --reload
```

The application will be available at: **http://127.0.0.1:8000/**

## Usage Workflow

### 1. **Enter Campaign Brief**
Fill in the form with:
- Client name (e.g., "Expedia")
- Campaign objective (Awareness or Direct Response)
- Market, budget, dates
- Select channels (DV360, Meta, Google Ads, etc.)
- Natural language prompt describing the campaign

### 2. **Resolve Brief**
Click "Resolve Brief" to send your prompt to the AI. The system will:
- Parse your requirements
- Generate channel allocation recommendations
- List assumptions and clarifying questions
- Create a structured traffic specification

### 3. **Generate Blueprint**
Click "Generate Blueprint" to convert the specification into detailed trafficking structures:
- DV360 insertion orders and line items
- Meta ad sets with audience targeting
- Google Ads campaigns with RSA ads
- CM360 placements and tracking tags
- And more...

### 4. **Run Key Checks**
Validate your blueprint with automated checks:
- Budget alignment (±2% tolerance)
- DV360 line item uniqueness
- Meta optimization alignment with objectives

### 5. **Approve & Export**
- Click "Approve" to record approval timestamp
- Click "Export to Platforms" to generate downloadable files:
  - DV360 Blueprint (JSON)
  - Linear TV IO (CSV)

## Configuration Options

Edit `.env` to customize:

```env
# OpenAI Configuration
OPENAI_API_KEY=your-key-here
OPENAI_MODEL=gpt-4o-mini

# Cost Controls
MAX_DAILY_COST=10.00
MAX_BATCH_SIZE=50

# Cache Settings
CACHE_MAX_AGE_HOURS=24

# CORS (comma-separated origins)
ALLOWED_ORIGINS=http://localhost:8000,http://127.0.0.1:8000
```

## Project Structure

```
Trafficker/
├── backend/
│   ├── main.py              # FastAPI application (1100+ lines)
│   └── __init__.py
├── frontend/
│   ├── index.html           # UI layout
│   ├── app.js               # Client-side logic
│   └── styles.css           # Custom styling
├── .env                     # Environment variables (DO NOT COMMIT)
├── .env.example             # Template for environment setup
├── .gitignore               # Git exclusions
├── requirements.txt         # Python dependencies
└── README.md                # This file
```

## Key Improvements

This codebase includes several production-ready improvements:

### Security
- ✅ Environment variable management with `.env.example`
- ✅ `.gitignore` configured to prevent secrets exposure
- ✅ CORS middleware with configurable origins
- ✅ Input validation on all API endpoints
- ✅ Comprehensive error handling

### Code Quality
- ✅ Pydantic models with field validation
- ✅ Type hints throughout
- ✅ Docstrings on all major functions
- ✅ Constants extracted from magic numbers
- ✅ Modular function design

### Reliability
- ✅ Cache cleanup mechanism (prevents memory leaks)
- ✅ Comprehensive logging for debugging
- ✅ Loading states in UI
- ✅ Detailed error messages
- ✅ Graceful fallback when LLM fails

## Development

### Running Tests
```bash
# Install development dependencies
pip install pytest pytest-asyncio

# Run tests (when test suite is added)
pytest
```

### Code Formatting
```bash
# Install formatting tools
pip install black isort

# Format code
black backend/
isort backend/
```

## Supported Channels

| Channel | Structures | Budget Focus |
|---------|------------|--------------|
| **DV360** | Insertion Orders → Line Items | Awareness: 23%, DR: 15% |
| **Meta** | Campaigns → Ad Sets → Ads | Awareness: 18%, DR: 20% |
| **Google Ads Search** | Campaigns → Ad Groups → RSAs | Awareness: 18%, DR: 35% |
| **Google Ads YouTube** | Video Campaigns → Ad Groups | Awareness: 22%, DR: 10% |
| **CM360** | Placements + Tracking Tags | Awareness: 7%, DR: 10% |
| **The Trade Desk** | Campaigns → Ad Groups | Awareness: 12%, DR: 10% |
| **Linear TV** | Vendor Lines (CSV) | Manual trafficking |

## Limitations

- **No Persistence**: All data is in-memory (cleared on restart)
- **Stubbed Exports**: Platform API integrations not implemented
- **Single Client**: Optimized for Expedia use case
- **No Authentication**: Not production-ready for multi-user scenarios

## Troubleshooting

**"OPENAI_API_KEY is not set" error:**
- Ensure `.env` file exists in project root
- Verify the API key is correctly formatted
- Check that virtual environment is activated

**Import errors:**
- Ensure virtual environment is activated
- Run `pip install -r requirements.txt` again

**Port already in use:**
- Change port: `uvicorn backend.main:app --port 8001 --reload`

**CORS errors in browser:**
- Add your frontend URL to `ALLOWED_ORIGINS` in `.env`

## License

This is a demonstration project for TAU Marketing Solutions' Switchboard platform.

## Support

For issues or questions, please create an issue in the repository.
