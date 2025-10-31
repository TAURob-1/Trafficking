import asyncio
import json
import logging
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.concurrency import run_in_threadpool
from openai import OpenAI
from pydantic import BaseModel, Field, field_validator, model_validator, ValidationError


load_dotenv()
logging.basicConfig(level=logging.INFO)

ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = ROOT / "frontend"

# Application Constants
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
DEFAULT_CURRENCY = "GBP"
BUDGET_TOLERANCE_PERCENT = 0.02  # 2% tolerance for budget validation
CACHE_CLEANUP_INTERVAL_SECONDS = 3600  # 1 hour
DEFAULT_CAMPAIGN_DURATION_DAYS = 30
LLM_TEMPERATURE = 0.2
LLM_MAX_OUTPUT_TOKENS = 1200

# Validation Limits
MAX_PROMPT_LENGTH = 2000
MIN_PROMPT_LENGTH = 10
MAX_CLIENT_NAME_LENGTH = 100
MAX_MARKET_NAME_LENGTH = 50
MAX_CHANNELS = 10
CURRENCY_CODE_LENGTH = 3

CHANNEL_SEAT_IDS: Dict[str, str] = {
    "GoogleAdsSearch": "GA-SEARCH-UK",
    "GoogleAdsYouTube": "GA-YOUTUBE-UK",
    "Meta": "333333",
    "CM360": "222222",
    "DV360": "111111",
    "TTD": "666666",
}

CHANNEL_WEIGHTS: Dict[str, Dict[str, float]] = {
    "Awareness": {
        "GoogleAdsSearch": 0.18,
        "GoogleAdsYouTube": 0.22,
        "Meta": 0.18,
        "CM360": 0.07,
        "DV360": 0.23,
        "TTD": 0.12,
    },
    "DirectResponse": {
        "GoogleAdsSearch": 0.35,
        "GoogleAdsYouTube": 0.1,
        "Meta": 0.2,
        "CM360": 0.1,
        "DV360": 0.15,
        "TTD": 0.1,
    },
}

CHANNEL_FOCUS: Dict[str, Dict[str, str]] = {
    "GoogleAdsSearch": {
        "Awareness": "Capture high-intent travel queries with sitelinks and price extensions.",
        "DirectResponse": "Drive package enquiries with lead forms and enhanced conversions.",
    },
    "GoogleAdsYouTube": {
        "Awareness": "YouTube Select travel moments with 15s hero creative and reach bidding.",
        "DirectResponse": "TrueView for Action pushing summer deal landers and remarketing audiences.",
    },
    "Meta": {
        "Awareness": "Advantage+ placements featuring carousel and Reels for destination inspiration.",
        "DirectResponse": "Lead-gen and website conversion ad sets with travel retargeting stacks.",
    },
    "CM360": {
        "Awareness": "Placement governance plus Floodlight tracking for cross-channel consistency.",
        "DirectResponse": "Tracker QA and trafficking packages mirrored to DV360 line items.",
    },
    "DV360": {
        "Awareness": "Programmatic reach with contextual travel PMPs and brand safety controls.",
        "DirectResponse": "Dynamic retargeting deals layered with CRM audiences and frequency caps.",
    },
    "TTD": {
        "Awareness": "Premium video PMP mix leveraging Expedia UID2 audiences.",
        "DirectResponse": "Retargeting and travel intent marketplaces with supply-path optimisation.",
    },
}


def normalise_objective(objective: str) -> str:
    """
    Normalize campaign objective to standard values.

    Args:
        objective: Raw objective string (e.g., "direct", "awareness")

    Returns:
        Normalized objective: "DirectResponse" or "Awareness"
    """
    return "DirectResponse" if objective.lower().startswith("direct") else "Awareness"


def default_dates() -> Dict[str, str]:
    """
    Generate default campaign dates (today to 30 days from now).

    Returns:
        Dictionary with 'start' and 'end' date strings in ISO format
    """
    today = date.today()
    end_day = min(today.day + DEFAULT_CAMPAIGN_DURATION_DAYS, 28)
    end_month = today.month + (1 if end_day < today.day else 0)
    end_year = today.year + (1 if end_month > 12 else 0)
    if end_month > 12:
        end_month -= 12
    end = date(end_year, end_month or 12, end_day)
    return {"start": str(today), "end": str(end)}


def build_channel_plan(objective: str, selected_channels: List[str]) -> List[Dict[str, Any]]:
    """
    Build a channel allocation plan with budget splits and focus areas.

    Args:
        objective: Campaign objective ("Awareness" or "DirectResponse")
        selected_channels: List of channel names to include in plan

    Returns:
        List of channel configurations with budget splits, focus, and seat IDs
    """
    if not selected_channels:
        return []
    objective_key = normalise_objective(objective)
    weights = CHANNEL_WEIGHTS.get(objective_key, CHANNEL_WEIGHTS["Awareness"])
    foci = CHANNEL_FOCUS

    total_weight = sum(weights.get(channel, 1.0) for channel in selected_channels)
    if total_weight == 0:
        total_weight = float(len(selected_channels))

    plan = []
    for channel in selected_channels:
        weight = weights.get(channel, 1.0)
        budget_split = round(weight / total_weight, 4)
        focus = foci.get(channel, {}).get(
            objective_key, "Trafficking focus to be refined during QA."
        )
        plan.append(
            {
                "channel": channel,
                "budget_split": budget_split,
                "focus": focus,
                "seat_id": CHANNEL_SEAT_IDS.get(channel),
            }
        )
    return plan


def build_summary(campaign: Dict[str, Any], channels: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Build a comprehensive trafficking summary with CATP breakdown.

    Args:
        campaign: Campaign information dictionary
        channels: List of channel configurations with structures

    Returns:
        Summary dict with total budget, channel breakdown, and creative highlights
    """
    total_budget = campaign.get("budget", {}).get("total", 0.0) or 0.0
    breakdown: List[Dict[str, Any]] = []
    creative_set: set[str] = set()

    def pct(value: float) -> float:
        if not total_budget:
            return 0.0
        return round((value / total_budget) * 100, 1)

    for channel in channels:
        channel_name = channel.get("channel")
        channel_budget = channel.get("budget", 0.0) or 0.0
        structures: Dict[str, Any] = {}

        if channel_name == "DV360":
            ios = channel.get("structure", {}).get("insertion_orders", [])
            structures["insertion_orders"] = len(ios)
            structures["line_items"] = sum(len(io.get("line_items", [])) for io in ios)
            for io in ios:
                for li in io.get("line_items", []):
                    creatives = li.get("creatives", [])
                    for creative in creatives:
                        creative_set.add(f"DV360 {creative.get('name', 'Creative')}")
        elif channel_name == "Meta":
            adsets = channel.get("adsets", [])
            structures["ad_sets"] = len(adsets)
            for adset in adsets:
                variations = adset.get("creatives", {}).get("variations", 0)
                ratios = adset.get("creatives", {}).get("ratios", [])
                creative_set.add(f"Meta {variations} variants @ ratios {', '.join(ratios)}")
        elif channel_name == "CM360":
            placements = channel.get("placements", [])
            structures["placements"] = len(placements)
            if placements:
                creative_set.add("CM360 trackers for display bundle")
        elif channel_name == "GoogleAdsSearch":
            campaigns = channel.get("campaigns", [])
            structures["campaigns"] = len(campaigns)
            structures["ad_groups"] = sum(len(c.get("ad_groups", [])) for c in campaigns)
            for campaign in campaigns:
                for ad_group in campaign.get("ad_groups", []):
                    for ad in ad_group.get("ads", []):
                        creative_set.add(f"Search RSA: {ad.get('cta', 'CTA')} ({', '.join(ad.get('headlines', [])[:1])})")
        elif channel_name == "GoogleAdsYouTube":
            campaigns = channel.get("campaigns", [])
            structures["campaigns"] = len(campaigns)
            ad_groups = sum(len(c.get("ad_groups", [])) for c in campaigns)
            structures["video_groups"] = ad_groups
            for campaign in campaigns:
                for ad_group in campaign.get("ad_groups", []):
                    for video in ad_group.get("videos", []):
                        creative_set.add(f"YouTube asset {video.get('asset_id')} ({video.get('cta')})")
        elif channel_name == "TTD":
            campaigns = channel.get("campaigns", [])
            structures["campaigns"] = len(campaigns)
            structures["ad_groups"] = sum(len(c.get("ad_groups", [])) for c in campaigns)
            for campaign in campaigns:
                for ad_group in campaign.get("ad_groups", []):
                    for creative in ad_group.get("creatives", []):
                        creative_set.add(f"TTD {creative.get('type')} {creative.get('asset')}")
        elif channel_name == "Linear TV":
            vendors = channel.get("vendors", [])
            structures["vendors"] = len(vendors)
            structures["lines"] = sum(len(vendor.get("lines", [])) for vendor in vendors)

        breakdown.append(
            {
                "channel": channel_name,
                "budget": channel_budget,
                "share_pct": pct(channel_budget),
                "focus": channel.get("focus"),
                "structures": structures,
            }
        )

    summary = {
        "total_budget": total_budget,
        "channel_breakdown": breakdown,
        "creative_highlights": sorted(creative_set),
        "notes": [
            "Counts reflect current blueprint; updates in YAML view propagate here.",
            "CATP (Channel & Tactic Plan) pairs budget split with tactic structures for trafficking handoff.",
        ],
    }

    return summary


class Question(BaseModel):
    label: str
    required: bool = False


class CampaignDates(BaseModel):
    start: str
    end: str

    @model_validator(mode='after')
    def validate_date_range(self) -> 'CampaignDates':
        """Validate that end date is after start date."""
        try:
            from datetime import datetime
            start_date = datetime.fromisoformat(self.start)
            end_date = datetime.fromisoformat(self.end)
            if end_date < start_date:
                raise ValueError("End date must be after start date")
        except ValueError as e:
            if "invalid" in str(e).lower() or "does not match" in str(e).lower():
                raise ValueError(f"Invalid date format. Use ISO format (YYYY-MM-DD): {e}")
            raise
        return self


class CampaignInfo(BaseModel):
    client: str = Field(..., min_length=1, max_length=MAX_CLIENT_NAME_LENGTH)
    market: str = Field(..., min_length=1, max_length=MAX_MARKET_NAME_LENGTH)
    brand: str = Field(..., min_length=1, max_length=MAX_CLIENT_NAME_LENGTH)
    objective: str
    budget: float = Field(..., gt=0, description="Budget must be positive")
    currency: str = Field(default=DEFAULT_CURRENCY, pattern="^[A-Z]{3}$")
    dates: CampaignDates
    prompt: str = Field(..., min_length=MIN_PROMPT_LENGTH, max_length=MAX_PROMPT_LENGTH)


class ChannelConfig(BaseModel):
    channel: str = Field(..., min_length=1, max_length=50)
    budget_split: float = Field(..., ge=0, le=1, description="Budget split must be between 0 and 1")
    focus: str = Field(..., min_length=1, max_length=500)
    seat_id: Optional[str] = Field(None, max_length=50)
    notes: Optional[str] = Field(None, max_length=1000)


class ResolveRequest(BaseModel):
    client_key: str = Field(..., examples=["expedia"], min_length=1, max_length=50)
    objective: str = Field(..., description="Awareness or DirectResponse")
    prompt: str = Field(..., min_length=MIN_PROMPT_LENGTH, max_length=MAX_PROMPT_LENGTH)
    channels: List[str] = Field(..., min_length=1, max_length=MAX_CHANNELS)
    instructions: Optional[str] = Field(None, description="Optional trafficking instructions to guide structure")

    @field_validator('channels')
    @classmethod
    def validate_channels(cls, v: List[str]) -> List[str]:
        """Validate that all channels are known channels."""
        valid_channels = set(CHANNEL_SEAT_IDS.keys())
        for channel in v:
            if channel not in valid_channels:
                raise ValueError(f"Unknown channel: {channel}. Valid channels: {', '.join(valid_channels)}")
        return v

    @field_validator('objective')
    @classmethod
    def validate_objective(cls, v: str) -> str:
        """Validate and normalize objective."""
        normalized = normalise_objective(v)
        if normalized not in ["Awareness", "DirectResponse"]:
            raise ValueError("Objective must be 'Awareness' or 'DirectResponse'")
        return normalized


class ResolvedPayload(BaseModel):
    summary: str
    assumptions: List[str]
    questions: List[Question]
    extras: List[str]
    campaign: CampaignInfo
    channels: List[ChannelConfig]


class TBlueprint(BaseModel):
    version: str = "1.0"
    campaign: Dict[str, Any]
    channels: List[Dict[str, Any]]
    policies: Dict[str, Any]
    qa_checks: List[str]
    summary: Dict[str, Any]


class CheckResult(BaseModel):
    name: str
    status: str
    message: str


class KeyChecksResponse(BaseModel):
    checks: List[CheckResult]


class ExportResponse(BaseModel):
    files: Dict[str, str]


class ExportItem(BaseModel):
    filename: str
    content: bytes
    media_type: str = "text/plain"
    created_at: datetime = Field(default_factory=datetime.now)


class LLMOrchestrator:
    """Thin wrapper around OpenAI to keep prompts organised."""

    RESOLUTION_SCHEMA = {
        "name": "resolution_payload",
        "schema": {
            "type": "object",
            "properties": {
                "summary": {"type": "string"},
                "assumptions": {
                    "type": "array",
                    "items": {"type": "string"},
                    "default": [],
                },
                "questions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "label": {"type": "string"},
                            "required": {"type": "boolean"},
                        },
                        "required": ["label"],
                    },
                    "default": [],
                },
                "extras": {
                    "type": "array",
                    "items": {"type": "string"},
                    "default": [],
                },
                "campaign": {
                    "type": "object",
                    "properties": {
                        "client": {"type": "string"},
                        "market": {"type": "string"},
                        "brand": {"type": "string"},
                        "objective": {"type": "string"},
                        "budget": {"type": "number"},
                        "currency": {"type": "string"},
                        "dates": {
                            "type": "object",
                            "properties": {
                                "start": {"type": "string"},
                                "end": {"type": "string"},
                            },
                            "required": ["start", "end"],
                        },
                        "prompt": {"type": "string"},
                    },
                    "required": [
                        "client",
                        "market",
                        "brand",
                        "objective",
                        "budget",
                        "currency",
                        "dates",
                        "prompt",
                    ],
                },
                "channels": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "channel": {"type": "string"},
                            "budget_split": {"type": "number"},
                            "focus": {"type": "string"},
                            "seat_id": {"type": "string"},
                            "notes": {"type": "string"},
                        },
                        "required": ["channel", "budget_split", "focus"],
                    },
                },
            },
            "required": [
                "summary",
                "assumptions",
                "questions",
                "extras",
                "campaign",
                "channels",
            ],
            "additionalProperties": False,
        },
    }

    def __init__(self) -> None:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY is not set.")
        self.client = OpenAI(api_key=api_key)
        self.model = os.getenv("OPENAI_MODEL", DEFAULT_OPENAI_MODEL)

    def _prompt_messages(self, request: ResolveRequest) -> List[Dict[str, Any]]:
        system_brief = (
            "You are Switchboard, a trafficking assistant for TAU Marketing. "
            "Given a planner prompt, produce a concise resolution JSON with the provided schema. "
            "Use past plan heuristics for Expedia when helpful. "
            "Keep to <=3 clarifying questions; choose only what is high impact."
        )
        selected_channels = ", ".join(request.channels)
        planner_context = (
            "Client key: {client}\n"
            "Primary objective: {objective}\n"
            "Planner prompt: {prompt}\n"
            "Selected channels: {channels}\n"
        ).format(
            client=request.client_key.title(),
            objective=request.objective,
            prompt=request.prompt,
            channels=selected_channels,
        )
        if request.instructions:
            planner_context += "Trafficking instructions:\n" + request.instructions + "\n"
        examples = (
            "Past Expedia Awareness allocations: DV360 23%, Google Ads YouTube 22%, Google Ads Search 18%, Meta 18%, TTD 12%, CM360 7%.\n"
            "Past Expedia DirectResponse allocations: Google Ads Search 35%, Meta 20%, DV360 15%, TTD 10%, CM360 10%, Google Ads YouTube 10%.\n"
            "Seat references: DV360 111111, CM360 222222, Meta 333333, Google Ads Search GA-SEARCH-UK, Google Ads YouTube GA-YOUTUBE-UK, TTD 666666.\n"
            "Always output ISO date strings (YYYY-MM-DD)."
        )
        return [
            {
                "role": "system",
                "content": [
                    {"type": "text", "text": system_brief},
                ],
            },
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": planner_context + "\n" + examples},
                ],
            },
        ]

    def _call_llm(self, request: ResolveRequest) -> Dict[str, Any]:
        messages = self._prompt_messages(request)
        response = self.client.responses.create(
            model=self.model,
            input=messages,
            temperature=LLM_TEMPERATURE,
            max_output_tokens=LLM_MAX_OUTPUT_TOKENS,
            response_format={"type": "json_schema", "json_schema": self.RESOLUTION_SCHEMA},
        )

        if not response.output:
            raise RuntimeError("Empty response from OpenAI.")

        content = response.output[0].content[0].text
        return json.loads(content)

    async def resolve(self, request: ResolveRequest) -> Dict[str, Any]:
        try:
            return await run_in_threadpool(self._call_llm, request)
        except Exception as exc:  # pragma: no cover - safety net
            logging.warning("LLM resolution failed, using fallback: %s", exc)
            return self._fallback_payload(request)

    def _fallback_payload(self, request: ResolveRequest) -> Dict[str, Any]:
        objective_key = normalise_objective(request.objective)
        selected_channels = request.channels or list(CHANNEL_SEAT_IDS.keys())
        plan_channels = build_channel_plan(objective_key, selected_channels)
        if not plan_channels:
            plan_channels = build_channel_plan(objective_key, list(CHANNEL_SEAT_IDS.keys()))

        dates = CampaignDates(**default_dates())
        budget = safe_parse_budget(request.prompt) or 250000.0

        # Add channel-specific notes to reflect advanced setups
        notes_by_channel = {
            "DV360": "Includes 12 retargeting display line items (4 audiences × 3 sizes) plus prospecting.",
            "Meta": "Multiple ad sets including retargeting; several ads per set.",
            "GoogleAdsSearch": "Multiple ad groups with expanded keyword variants and RSA variations.",
            "GoogleAdsYouTube": "Multiple ad groups with several video assets.",
            "CM360": "Placement bundle prepared for display sizes with trackers.",
            "TTD": "Multiple premium video ad groups including retargeting.",
        }
        for ch in plan_channels:
            if ch.get("channel") in notes_by_channel:
                ch["notes"] = notes_by_channel[ch["channel"]]

        return {
            "summary": f"Fallback resolution generated for Expedia {objective_key}.",
            "assumptions": [
                "Budget and dates defaulted due to LLM fallback.",
                "Retargeting audiences: 4 segments (Site 14d, Site 30d, Cart 7d, Searchers 14d).",
                "Display retargeting: one line per size per audience (12 total, across 300x250, 300x600, 970x250).",
                "Meta: multiple ad sets (broad + retargeting) with multiple ads per set.",
                "Search: multiple ad groups and broader keyword coverage with RSA variations.",
            ],
            "questions": [
                {"label": "Preferred retargeting depth for DV360?", "required": False},
            ],
            "extras": [
                "Ensure Expedia brand tone aligns across creatives.",
            ],
            "campaign": {
                "client": "Expedia",
                "market": "UK",
                "brand": "Expedia",
                "objective": objective_key,
                "budget": budget,
                "currency": "GBP",
                "dates": dates.model_dump(),
                "prompt": request.prompt,
            },
            "channels": plan_channels,
        }


def parse_budget(prompt: str) -> Optional[float]:
    """
    Extract budget value from prompt text.

    Supports formats like "£350k", "350K", "350,000", etc.

    Args:
        prompt: Text prompt containing budget information

    Returns:
        Parsed budget as float, or None if no budget found
    """
    match = re.search(r"£?\s*([\d,.]+)\s*[kK]", prompt)
    if match:
        return float(match.group(1).replace(",", "")) * 1000
    match = re.search(r"£?\s*([\d,.]+)", prompt)
    if match:
        return float(match.group(1).replace(",", ""))
    return None


def safe_parse_budget(prompt: str) -> Optional[float]:
    """Extract a budget number from free text, handling £/$/€ and 'k'."""
    # Look for e.g. "GBP 350k", "£350k", "350k"
    match = re.search(r"(?i)(?:GBP|USD|EUR|£|\$|€)?\s*([\d,.]+)\s*[kK]", prompt)
    if match:
        try:
            return float(match.group(1).replace(",", "")) * 1000
        except ValueError:
            pass
    # Fallback plain number with optional currency symbol
    match = re.search(r"(?i)(?:GBP|USD|EUR|£|\$|€)?\s*([\d,.]+)", prompt)
    if match:
        try:
            return float(match.group(1).replace(",", ""))
        except ValueError:
            return None
    return None


def blueprint_from_resolved(resolved: ResolvedPayload) -> TBlueprint:
    """
    Convert a resolved specification into a complete trafficking blueprint.

    Generates channel-specific structures (line items, ad sets, campaigns, etc.)
    for all included channels with budgets, audiences, and creative specs.

    Args:
        resolved: Resolved campaign specification from LLM

    Returns:
        Complete TBlueprint with campaign, channels, policies, and QA checks
    """
    campaign = {
        "client": resolved.campaign.client,
        "brand": resolved.campaign.brand,
        "market": resolved.campaign.market,
        "objective": resolved.campaign.objective,
        "budget": {
            "total": resolved.campaign.budget,
            "currency": resolved.campaign.currency,
        },
        "dates": resolved.campaign.dates.model_dump(),
        "naming": {
            "pattern": "{client}_{objective}_{market}_{chan}_{fmt}_{seq}",
            "tokens": {
                "client": resolved.campaign.client,
                "market": resolved.campaign.market,
                "objective": "AW" if "aware" in resolved.campaign.objective.lower() else "DR",
            },
        },
        "prompt": resolved.campaign.prompt,
    }

    total_budget = resolved.campaign.budget
    channels = []
    for channel in resolved.channels:
        channel_budget = round(total_budget * channel.budget_split, 2)
        base_config = {
            "channel": channel.channel,
            "budget": channel_budget,
            "focus": channel.focus,
            "seat_id": channel.seat_id,
        }
        channel_name = channel.channel
        objective_key = resolved.campaign.objective

        if channel_name == "DV360":
            sizes = ["300x250", "300x600", "970x250"]
            retarget_audiences = [
                {"label": "Site 14d", "segment": "Expedia_Site_Visitors_14d"},
                {"label": "Site 30d", "segment": "Expedia_Site_Visitors_30d"},
                {"label": "Cart 7d", "segment": "Expedia_Cart_Abandoners_7d"},
                {"label": "Searchers 14d", "segment": "Expedia_Searchers_14d"},
            ]
            prospecting_budget = round(channel_budget * 0.6, 2)
            retargeting_budget = round(channel_budget - prospecting_budget, 2)
            per_rt_li_budget = round(retargeting_budget / (len(retarget_audiences) * len(sizes)), 2) if retargeting_budget else 0.0

            retarget_li: List[Dict[str, Any]] = []
            for aud in retarget_audiences:
                for sz in sizes:
                    retarget_li.append(
                        {
                            "name": f"RT - {aud['label']} - {sz}",
                            "formats": [sz],
                            "bidding": {"type": "cpc", "value": 2.1},
                            "budget": per_rt_li_budget,
                            "audiences": {
                                "include": [aud["segment"]],
                                "exclude": ["Expedia_Recent_Bookers_7d"],
                            },
                            "creatives": [
                                {"name": f"{sz} Retargeting v1"},
                                {"name": f"{sz} Retargeting v2"},
                            ],
                        }
                    )

            base_config["structure"] = {
                "insertion_orders": [
                    {
                        "name": "Expedia Master IO",
                        "budget": channel_budget,
                        "line_items": [
                            {
                                "name": "Prospecting Display",
                                "formats": ["300x250", "160x600", "970x250"],
                                "bidding": {"type": "cpm", "value": 3.2},
                                "budget": prospecting_budget,
                                "audiences": {
                                    "include": ["Expedia_LAL_1%", "Travel_Intenders"],
                                    "exclude": ["Expedia_Recent_Bookers_30d"],
                                },
                                "creatives": [
                                    {"name": "Prospecting 300x250"},
                                    {"name": "Prospecting 160x600"},
                                    {"name": "Prospecting 970x250"},
                                ],
                            },
                            {
                                "name": "Prospecting Display PMP",
                                "formats": ["300x250", "300x600"],
                                "bidding": {"type": "cpm", "value": 3.5},
                                "audiences": {"include": ["Premium Travel PMPs"]},
                            },
                            {
                                "name": "Prospecting Native Open",
                                "formats": ["Native"],
                                "bidding": {"type": "cpm", "value": 2.4},
                                "audiences": {"include": ["Contextual Travel"]},
                            },
                            {
                                "name": "Mid OLV Open",
                                "formats": ["OLV In-Stream"],
                                "bidding": {"type": "cpm", "value": 6.0},
                                "audiences": {"include": ["Affinity Travelers"]},
                            },
                            {
                                "name": "Mid OLV PMP",
                                "formats": ["OLV In-Stream"],
                                "bidding": {"type": "cpm", "value": 7.5},
                                "audiences": {"include": ["Premium OLV PMPs"]},
                            },
                            *retarget_li,
                        ],
                    }
                ]
            }
            base_config["brand_safety"] = {
                "content_labels": "strict",
                "prebid_suitability": True,
                "custom_blocklist": True,
            }
            base_config["frequency_caps"] = {
                "prospecting": "2-3/day",
                "retargeting": "3-5/day",
            }
            base_config["inventory"] = {
                "allowlist": ["premium travel domains", "travel PMPs"],
                "exploration_share": 0.1,
            }
        elif channel_name == "Meta":
            base_config["adsets"] = [
                {
                    "name": "Meta Broad Reach" if "Aware" in resolved.campaign.objective else "Meta Lead Gen",
                    "optimization": "REACH" if "Aware" in resolved.campaign.objective else "LEAD",
                    "placements": "Advantage+",
                    "daily_budget": round(channel_budget * 0.6 / 30, 2),
                    "audiences": {
                        "include": ["Expedia_Prospects_LAL_1%"],
                        "exclude": ["Expedia_Recent_Bookers_14d"],
                    },
                    "creatives": {
                        "ratios": ["1:1", "9:16"],
                        "variations": 4,
                    },
                    "ads": [
                        {"name": "Hero 15s", "format": "video", "ratios": ["9:16", "1:1"]},
                        {"name": "Carousel Destinations", "format": "carousel", "cards": 5},
                    ],
                },
                {
                    "name": "Meta Retargeting 14-30d",
                    "optimization": "CONVERSIONS" if "Direct" in objective_key else "REACH",
                    "placements": "Advantage+",
                    "daily_budget": round(channel_budget * 0.4 / 30, 2),
                    "audiences": {
                        "include": ["Expedia_Site_Visitors_14d", "Expedia_Site_Visitors_30d"],
                        "exclude": ["Expedia_Recent_Bookers_7d"],
                    },
                    "creatives": {
                        "ratios": ["1:1", "4:5", "9:16"],
                        "variations": 3,
                    },
                    "ads": [
                        {"name": "Offer Static 1:1", "format": "image", "ratio": "1:1"},
                        {"name": "Offer Story 9:16", "format": "image", "ratio": "9:16"},
                        {"name": "UGC Test 4:5", "format": "image", "ratio": "4:5"},
                    ],
                },
            ]
        elif channel_name == "CM360":
            sizes_display = ["300x250", "300x600", "160x600", "728x90", "970x250", "320x50"]
            sizes_native = ["Responsive", "1:1", "4:5", "9:16"]
            sizes_olv = ["1920x1080", "1280x720"]
            placements: List[Dict[str, Any]] = []
            # Build display/native/OLV placements for Open vs PMP
            for deal in ("Open", "PMP"):
                placements.append({
                    "name": f"Display {deal}",
                    "sizes": sizes_display,
                    "tracking": ["Click", "Impression"],
                })
                placements.append({
                    "name": f"Native {deal}",
                    "sizes": sizes_native,
                    "tracking": ["Click", "Impression"],
                })
                placements.append({
                    "name": f"OLV {deal}",
                    "sizes": sizes_olv,
                    "tracking": ["View", "Quartiles"],
                })
            base_config["placements"] = placements
            base_config["retargeting_tiers"] = ["0-24h", "1-3d", "4-7d", "8-30d"]
            base_config["notes"] = "CM360 placements expanded to mirror Display/Native/OLV across Open and PMP."
        elif channel_name == "GoogleAdsSearch":
            base_config["campaigns"] = [
                {
                    "name": "Expedia UK Search Core",
                    "objective": "LEAD" if "Direct" in objective_key else "TRAFFIC",
                    "bidding": "tCPA" if "Direct" in objective_key else "MaximizeClicks",
                    "target": 18.0 if "Direct" in objective_key else None,
                    "ad_groups": [
                        {
                            "name": "Brand Terms",
                            "match_types": ["Exact", "Phrase"],
                            "keywords": ["expedia", "expedia uk", "expedia flights", "expedia hotels"],
                            "ads": [
                                {
                                    "type": "RSA",
                                    "headlines": ["Book with Expedia UK", "Flexible Travel Deals"],
                                    "descriptions": ["Plan your trip and save.", "Bundle flights + hotels for more value."],
                                    "cta": "Book Now",
                                },
                                {
                                    "type": "RSA",
                                    "headlines": ["Expedia Official Site", "Find Your Perfect Stay"],
                                    "descriptions": ["Millions of properties worldwide.", "Save with member prices."],
                                    "cta": "Explore",
                                },
                            ],
                        },
                        {
                            "name": "Non-Brand Travel",
                            "match_types": ["Broad"],
                            "keywords": [
                                "uk city breaks",
                                "summer package holidays",
                                "cheap flights to europe",
                                "weekend getaways",
                            ],
                            "ads": [
                                {
                                    "type": "RSA",
                                    "headlines": ["Discover UK City Breaks", "Expedia Summer Escapes"],
                                    "descriptions": [
                                        "Flexible packages with free cancellation.",
                                        "Save by bundling flight + hotel with Expedia.",
                                    ],
                                    "cta": "See Offers",
                                },
                            ],
                        },
                        {
                            "name": "Deals & Last Minute",
                            "match_types": ["Phrase", "Broad"],
                            "keywords": ["last minute hotel deals", "late deals", "cheap package holidays"],
                            "ads": [
                                {
                                    "type": "RSA",
                                    "headlines": ["Last-Minute Hotel Deals", "Save on Packages"],
                                    "descriptions": ["Exclusive savings for late bookings.", "Bundle and save more."],
                                    "cta": "Save Now",
                                },
                            ],
                        },
                    ],
                }
            ]
        elif channel_name == "GoogleAdsYouTube":
            base_config["campaigns"] = [
                {
                    "name": "Expedia UK YouTube Inspire",
                    "format": "VideoReach",
                    "bidding": "CPM",
                    "ad_groups": [
                        {
                            "name": "Travel Intenders",
                            "audiences": ["Affinity Travelers", "Search data: Summer Holidays"],
                            "placements": ["YouTube Select / Travel"],
                            "videos": [
                                {"asset_id": "expedia-uk-hero-15", "length_seconds": 15, "cta": "Plan Your Trip"},
                                {"asset_id": "expedia-uk-hero-06", "length_seconds": 6, "cta": "Discover Deals"},
                            ],
                        },
                        {
                            "name": "Remarketing Viewers",
                            "audiences": ["Expedia YouTube Engagers 30d", "Website Visitors 14d"],
                            "videos": [
                                {"asset_id": "expedia-uk-offer-15", "length_seconds": 15, "cta": "Book & Save"},
                            ],
                        },
                    ],
                }
            ]
        elif channel_name == "TTD":
            base_config["campaigns"] = [
                {
                    "name": "Expedia UK Premium Video",
                    "inventory": ["Channel 4 On Demand", "Discovery+", "UKTV Play"],
                    "structure": "Funnel × Product (Flights/Hotels/Packages)",
                    "ad_groups": [
                        {
                            "name": "Prospecting - Contextual",
                            "product": "Packages",
                            "audiences": ["Contextual Travel", "3P Intent"],
                            "frequency_cap": "2/7",
                            "creatives": [
                                {"type": "Video", "length": "15s", "asset": "expedia_pkg_15"},
                                {"type": "Video", "length": "30s", "asset": "expedia_pkg_30"},
                            ],
                        },
                        {
                            "name": "Prospecting - PMPs",
                            "product": "Flights",
                            "audiences": ["Premium Travel PMPs"],
                            "frequency_cap": "2/7",
                            "creatives": [
                                {"type": "Video", "length": "15s", "asset": "expedia_flights_15"},
                            ],
                        },
                        {
                            "name": "Mid - CTV",
                            "product": "Packages",
                            "inventory": ["CTV"],
                            "frequency_cap": "1-2/week",
                            "creatives": [
                                {"type": "CTV", "length": "15s", "asset": "expedia_ctv_15"},
                            ],
                        },
                        {
                            "name": "Retargeting - Ultra Fresh 0-6h",
                            "product": "All",
                            "audiences": ["Cart Abandoners 0-6h"],
                            "frequency_cap": "5/7",
                            "bidding": "Highest Value",
                            "creatives": [
                                {"type": "Video", "length": "15s", "asset": "expedia_rt_06h_15"},
                            ],
                        },
                        {
                            "name": "Retargeting - Tiers 1-30d",
                            "product": "All",
                            "audiences": ["Checkout 0-24h", "Deep Product 1-3d", "Searchers 4-7d", "Browsers 8-30d"],
                            "frequency_cap": "3-5/7",
                            "creatives": [
                                {"type": "Video", "length": "15s", "asset": "expedia_rt_15"},
                            ],
                        },
                    ],
                    "koa": {"optimize": "ROAS", "lock_budgets_by_funnel": True, "data_fees_cap": 0.10},
                }
            ]
        elif channel_name == "Linear TV":
            base_config["vendors"] = [
                {"name": "Sky Media", "lines": ["Sky Atlantic Primetime 30s x 40 GRPs"]},
                {"name": "ITV", "lines": ["ITV1 Evening 30s x 35 GRPs"]},
            ]
        channels.append(base_config)

    policies = {
        "consent": {"gdpr_required": True},
        "brand_safety": {"garm_tier": "standard"},
    }

    qa_checks = [
        "Budget sum matches objective total",
        "All ad sizes valid per channel",
        "Retargeting lists confirmed with CRM owner",
    ]

    summary = build_summary(campaign, channels)

    return TBlueprint(
        version="1.0",
        campaign=campaign,
        channels=channels,
        policies=policies,
        qa_checks=qa_checks,
        summary=summary,
    )


def run_budget_checks(blueprint: TBlueprint) -> List[CheckResult]:
    """
    Validate blueprint against key trafficking requirements.

    Checks include:
    - Budget alignment (planned vs declared within tolerance)
    - DV360 line item uniqueness
    - Meta optimization alignment with objective

    Args:
        blueprint: Complete trafficking blueprint

    Returns:
        List of check results with pass/fail status
    """
    checks: List[CheckResult] = []
    planned_total = sum(channel.get("budget", 0.0) for channel in blueprint.channels)
    declared_total = blueprint.campaign.get("budget", {}).get("total", 0.0)

    if declared_total:
        delta = abs(planned_total - declared_total)
        status = "pass" if delta <= declared_total * BUDGET_TOLERANCE_PERCENT else "fail"
        checks.append(
            CheckResult(
                name="Budget alignment",
                status=status,
                message=f"Planned {planned_total:,.0f} vs declared {declared_total:,.0f} (Δ={delta:,.0f})",
            )
        )

    dv360_line_items = next(
        (channel for channel in blueprint.channels if channel.get("channel") == "DV360"),
        None,
    )
    if dv360_line_items:
        line_items = dv360_line_items.get("structure", {}).get("insertion_orders", [])[0].get("line_items", [])
        names = {li["name"] for li in line_items if "name" in li}
        status = "pass" if len(names) == len(line_items) else "fail"
        checks.append(
            CheckResult(
                name="DV360 unique line items",
                status=status,
                message="Unique names enforced for DV360 line items.",
            )
        )

    meta_adsets = next(
        (channel for channel in blueprint.channels if channel.get("channel") == "Meta"),
        None,
    )
    if meta_adsets:
        adsets = meta_adsets.get("adsets", [])
        has_lead = any(adset.get("optimization") == "LEAD" for adset in adsets)
        status = "pass" if has_lead or "aware" in blueprint.campaign.get("objective", "").lower() else "fail"
        checks.append(
            CheckResult(
                name="Meta optimization",
                status=status,
                message="Meta optimization matches objective assumptions.",
            )
        )

    return checks


EXPORT_CACHE: Dict[str, ExportItem] = {}
CACHE_MAX_AGE_HOURS = int(os.getenv("CACHE_MAX_AGE_HOURS", "24"))


def cache_export(filename: str, content: str, media_type: str = "text/plain") -> str:
    """
    Cache an export file and return its download URL.

    Args:
        filename: Name of the file to export
        content: File content as string
        media_type: MIME type of the file

    Returns:
        Download URL for the cached file
    """
    file_id = str(uuid4())
    EXPORT_CACHE[file_id] = ExportItem(
        filename=filename,
        content=content.encode("utf-8"),
        media_type=media_type,
    )
    return f"/export/download/{file_id}"


def cleanup_old_cache_entries() -> int:
    """
    Remove cache entries older than CACHE_MAX_AGE_HOURS.

    Returns:
        Number of entries removed
    """
    cutoff_time = datetime.now() - timedelta(hours=CACHE_MAX_AGE_HOURS)
    to_remove = [
        file_id
        for file_id, item in EXPORT_CACHE.items()
        if item.created_at < cutoff_time
    ]

    for file_id in to_remove:
        del EXPORT_CACHE[file_id]

    if to_remove:
        logging.info(f"Cleaned up {len(to_remove)} old cache entries")

    return len(to_remove)


app = FastAPI(title="Switchboard Demo", version="0.1.0")

# Configure CORS
ALLOWED_ORIGINS = os.getenv("ALLOWED_ORIGINS", "http://localhost:8000,http://127.0.0.1:8000").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
    max_age=3600,
)


# Custom Exception Handlers
@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Handle validation errors with detailed messages."""
    errors = []
    for error in exc.errors():
        field = " -> ".join(str(loc) for loc in error["loc"])
        errors.append(f"{field}: {error['msg']}")

    logging.warning(f"Validation error on {request.url}: {errors}")
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"detail": "Validation error", "errors": errors},
    )


@app.exception_handler(ValueError)
async def value_error_handler(request: Request, exc: ValueError) -> JSONResponse:
    """Handle value errors."""
    logging.warning(f"Value error on {request.url}: {str(exc)}")
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"detail": str(exc)},
    )


@app.exception_handler(Exception)
async def general_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Handle unexpected errors."""
    logging.error(f"Unexpected error on {request.url}: {str(exc)}", exc_info=True)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "An unexpected error occurred. Please try again later."},
    )


app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")

orchestrator = LLMOrchestrator()


# Background task for cache cleanup
@app.on_event("startup")
async def startup_event():
    """Start background tasks on startup."""
    asyncio.create_task(periodic_cache_cleanup())
    logging.info("Application started successfully")


async def periodic_cache_cleanup():
    """Periodically clean up old cache entries."""
    while True:
        try:
            await asyncio.sleep(CACHE_CLEANUP_INTERVAL_SECONDS)
            cleanup_old_cache_entries()
        except Exception as e:
            logging.error(f"Error in cache cleanup task: {e}", exc_info=True)


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html")


@app.post("/resolve", response_model=ResolvedPayload)
async def resolve(request: ResolveRequest) -> ResolvedPayload:
    logging.info(f"Resolve request received for client: {request.client_key}, channels: {request.channels}")
    resolved_dict = await orchestrator.resolve(request)

    # Ensure channel list aligns with user selection; rebuild if needed.
    channels = [
        channel
        for channel in resolved_dict.get("channels", [])
        if channel.get("channel") in request.channels
    ]
    if not channels:
        channels = build_channel_plan(request.objective, request.channels)
    else:
        # Fill missing seat IDs/focus values from defaults.
        objective_key = normalise_objective(request.objective)
        for channel in channels:
            channel_name = channel.get("channel")
            channel.setdefault("seat_id", CHANNEL_SEAT_IDS.get(channel_name))
            channel.setdefault(
                "focus",
                CHANNEL_FOCUS.get(channel_name, {}).get(
                    objective_key, "Trafficking focus to be refined during QA."
                ),
            )
    resolved_dict["channels"] = channels

    detected_budget = safe_parse_budget(request.prompt)
    if detected_budget:
        resolved_dict["campaign"]["budget"] = detected_budget

    # Normalize budget splits to sum to 1.0 for the blueprint step.
    splits = sum(channel["budget_split"] for channel in resolved_dict["channels"])
    if splits:
        for channel in resolved_dict["channels"]:
            channel["budget_split"] = round(channel["budget_split"] / splits, 4)

    # Inject advanced setup assumptions if missing
    adv_markers = [
        "Retargeting audiences: 4 segments",
        "Display retargeting: one line per size",
        "Meta: multiple ad sets",
        "Search: multiple ad groups",
    ]
    assumptions = resolved_dict.get("assumptions", []) or []
    for marker in adv_markers:
        if not any(marker.split(":")[0] in a for a in assumptions):
            assumptions.append(marker)
    resolved_dict["assumptions"] = assumptions

    # Ensure channel notes are present for UI
    notes_by_channel = {
        "DV360": "Includes 12 retargeting display line items (4 audiences × 3 sizes) plus prospecting.",
        "Meta": "Multiple ad sets including retargeting; several ads per set.",
        "GoogleAdsSearch": "Multiple ad groups with expanded keyword variants and RSA variations.",
        "GoogleAdsYouTube": "Multiple ad groups with several video assets.",
        "CM360": "Placement bundle prepared for display sizes with trackers.",
        "TTD": "Multiple premium video ad groups including retargeting.",
    }
    for ch in resolved_dict.get("channels", []):
        ch.setdefault("notes", notes_by_channel.get(ch.get("channel")))

    # Append any free-form trafficking instructions to extras for visibility
    if getattr(request, "instructions", None):
        extras_list = resolved_dict.get("extras", []) or []
        extras_list.extend([line.strip() for line in request.instructions.splitlines() if line.strip()])
        resolved_dict["extras"] = extras_list

    logging.info(f"Successfully resolved brief for {resolved_dict.get('campaign', {}).get('client', 'unknown')}")
    return ResolvedPayload.model_validate(resolved_dict)


@app.post("/tblueprint", response_model=TBlueprint)
async def tblueprint(payload: ResolvedPayload) -> TBlueprint:
    logging.info(f"Blueprint generation requested for campaign: {payload.campaign.client}")
    blueprint = blueprint_from_resolved(payload)
    logging.info(f"Blueprint generated with {len(blueprint.channels)} channels")
    return blueprint


@app.post("/key_checks", response_model=KeyChecksResponse)
async def key_checks(blueprint: TBlueprint) -> KeyChecksResponse:
    logging.info(f"Running key checks for campaign")
    checks = run_budget_checks(blueprint)
    if not checks:
        checks = [
            CheckResult(
                name="No checks executed",
                status="fail",
                message="Blueprint missing key structures required for validation.",
            )
        ]
    passed = sum(1 for check in checks if check.status == "pass")
    logging.info(f"Key checks completed: {passed}/{len(checks)} passed")
    return KeyChecksResponse(checks=checks)


@app.post("/export", response_model=ExportResponse)
async def export_blueprint(blueprint: TBlueprint) -> ExportResponse:
    logging.info("Export request received")
    downloads: Dict[str, str] = {}
    dv360 = next((channel for channel in blueprint.channels if channel.get("channel") == "DV360"), None)
    if dv360:
        content = {
            "campaign": blueprint.campaign,
            "dv360_structure": dv360.get("structure", {}),
        }
        downloads["DV360 Blueprint"] = cache_export(
            "expedia_dv360_blueprint.json", json.dumps(content, indent=2)
        )

    linear = next((channel for channel in blueprint.channels if channel.get("channel") == "Linear TV"), None)
    if linear:
        csv_lines = ["Vendor,Line"]
        for vendor in linear.get("vendors", []):
            for line in vendor.get("lines", []):
                csv_lines.append(f"{vendor.get('name')},{line}")
        downloads["Linear IO CSV"] = cache_export(
            "expedia_linear_io.csv", "\n".join(csv_lines), media_type="text/csv"
        )

    logging.info(f"Export completed: {len(downloads)} files generated")
    return ExportResponse(files=downloads)


@app.get("/export/download/{file_id}")
async def download_export(file_id: str) -> StreamingResponse:
    item = EXPORT_CACHE.get(file_id)
    if not item:
        logging.warning(f"Download attempted for non-existent file_id: {file_id}")
        raise HTTPException(status_code=404, detail="Export not found.")

    logging.info(f"File download: {item.filename}")
    return StreamingResponse(
        content=iter([item.content]),
        media_type=item.media_type,
        headers={"Content-Disposition": f'attachment; filename="{item.filename}"'},
    )
