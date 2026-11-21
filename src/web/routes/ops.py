"""Operational routes such as health checks."""

import asyncio

from fastapi import APIRouter

from src.domain.models import SystemHealthSnapshot
from src.web.dependencies import GetSystemHealthUseCaseDep

router = APIRouter()


@router.get("/health")
async def health_check(use_case: GetSystemHealthUseCaseDep) -> SystemHealthSnapshot:
    """Health check endpoint for monitoring."""
    return await asyncio.to_thread(use_case.execute)
