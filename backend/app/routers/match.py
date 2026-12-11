from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..database import get_db
from ..matching import match_candidates
from ..models import User
from ..schemas import MatchRequest, MatchResponse
from ..security import get_current_user

router = APIRouter(tags=["match"])


@router.post("/match", response_model=MatchResponse)
def match(
    body: MatchRequest,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    candidates = match_candidates(
        db, server_id=body.serverId, filename=body.filename, mapping_id=body.mappingId
    )
    return {"candidates": candidates, "ambiguous": len(candidates) > 1}
