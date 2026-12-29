"""The Progress page and the Excel export."""

from fastapi import APIRouter, Response

from ..core import db
from ..core.clock import today
from ..study import progress

router = APIRouter()
EXCEL = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.get("/api/dashboard")
def dashboard():
    with db.session() as con:
        return progress.summary(con, today())


@router.get("/api/export.xlsx")
def export():
    name = f"codely-{today().isoformat()}.xlsx"
    return Response(
        progress.workbook(), media_type=EXCEL, headers={"Content-Disposition": f'attachment; filename="{name}"'}
    )
