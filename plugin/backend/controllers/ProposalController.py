from fastapi import APIRouter, HTTPException

from models.dataclasses.EditProposal import EditProposal
from services.NoteEditService import NoteEditService


def create_proposal_router(service: NoteEditService) -> APIRouter:
    router = APIRouter(prefix="/proposals", tags=["note edits"])

    def _run(action, proposal_id: int) -> EditProposal:
        try:
            return action(proposal_id)
        except LookupError:
            raise HTTPException(status_code=404, detail="Nie znaleziono propozycji zmiany.")
        except PermissionError as exc:
            raise HTTPException(status_code=409, detail=str(exc))

    @router.post("/{proposal_id}/apply", response_model=EditProposal)
    def apply_proposal(proposal_id: int) -> EditProposal:
        return _run(service.apply, proposal_id)

    @router.post("/{proposal_id}/reject", response_model=EditProposal)
    def reject_proposal(proposal_id: int) -> EditProposal:
        return _run(service.reject, proposal_id)

    return router
