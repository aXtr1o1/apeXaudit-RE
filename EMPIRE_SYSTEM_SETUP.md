# Empire Pre-Sales Call Review System

## Overview
The backend has been updated to use the Empire scoring rubric based on the extracted scoring criteria, calling script, and reckoner files from the Empire folder.

## Changes Made

### 1. New Rubric File Created
- **File**: `api/empire_rubric.yaml`
- **Total Points**: 100
- **Number of Criteria**: 19

### 2. Scoring Criteria
The Empire rubric includes the following criteria based on the extracted scoring Excel:

1. **Greeting & Introduced Self** (5 points)
2. **Brand Intro** (5 points)
3. **Purpose of Call** (5 points)
4. **Reaching Decision Maker/RPC** (6 points)
5. **Effective Probing** (10 points)
6. **Project Knowledge** (12 points) - Highest weight
7. **Objection Handling** (8 points)
8. **Follow Up** (10 points)
9. **Call Control** (6 points)
10. **Disposition** (5 points)
11. **Enthusiasm** (5 points)
12. **Active Listening** (6 points)
13. **Confidence** (5 points)
14. **Professional** (5 points)
15. **Language and Grammar** (4 points)
16. **Clarity of Speech** (4 points)
17. **Tone and Voice Modulation** (4 points)
18. **Thanking Customer** (4 points)
19. **Closing Script** (6 points)

### 3. Configuration Updated
- **File**: `api/config.py`
- Changed default rubric path from `api/gsquare_pointing.yaml` to `api/empire_rubric.yaml`

### 4. API Title Updated
- **File**: `api/main.py`
- Changed FastAPI title from "GSquare Deal Review API" to "Empire Deal Review API"

## Scoring System

Each criterion is scored using a three-tier system:
- **Good**: Fully addressed with clear evidence (full points)
- **Neutral**: Partially addressed (approximately half points)
- **Bad**: Insufficient or missing evidence (0 points)

The total score is calculated as a percentage of 100 points.

## Empire-Specific Elements

The rubric is tailored for Empire calls based on:
- **Calling Script**: Pre-sales script structure and flow
- **Scoring Criteria**: 19 evaluation criteria from the scoring Excel
- **Ready Reckoner**: Project details, features, and talking points

### Key Empire Project Details (from calling script):
- Project: Adityaram Empire Phase 2
- Location: Kelambakkam, OMR (Pudupakkam)
- Plot Sizes: 617 sq.ft to 3777 sq.ft (Actual sizes)
- Pricing: Rs. 6000-6300 per sq.ft
- Price Range: Rs. 42 Lakhs to Rs. 2.45 Crores
- Approvals: DTCP & RERA Approved
- Total Plots: 223 plots in Phase 2
- Land Extent: 12 acres with 1.5 acres open park
- Amenities: 20+ world-class amenities

## Usage

The backend will now automatically use the Empire rubric for all scoring operations:
- `/review-deal` endpoint
- `/final-report` endpoint
- `/score` endpoint

No code changes are needed in the frontend - the API will use the new rubric automatically.

## Switching Back to GSquare

If you need to switch back to the GSquare rubric, update `api/config.py`:
```python
rubric_path: Path = Path("api/gsquare_pointing.yaml")
```

## Testing

To test the new rubric:
1. Start the backend server
2. Use the `/review-deal` or `/final-report` endpoints
3. The scoring will be based on the 19 Empire criteria
4. Results will show scores out of 100 points with breakdown by criterion

## Files Modified

1. `api/config.py` - Updated default rubric path
2. `api/main.py` - Updated API title
3. `api/empire_rubric.yaml` - New rubric file (created)

## Files Referenced (Not Modified)

1. `fuel-docs/Empire/Empire-Calling Script.pdf` - Calling script structure
2. `fuel-docs/Empire/Emprie call Scorings.xlsx` - Scoring criteria
3. `fuel-docs/Empire/Ready Reckoner-Empire.xlsx` - Project details and features
