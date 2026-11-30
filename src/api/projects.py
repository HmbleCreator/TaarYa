"""Research project API."""
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from src.api._errors import translate_backend_errors
from src.repositories import projects as repository

router = APIRouter(prefix="/projects", tags=["Projects"])


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)


class ProjectItemCreate(BaseModel):
    item_type: Literal["search", "star", "paper", "region"]
    title: str = Field(min_length=1, max_length=240)
    payload: dict[str, Any] = Field(default_factory=dict)


def _require_project(project_id: str) -> None:
    if not repository.project_exists(project_id):
        raise HTTPException(status_code=404, detail="Project not found")


@router.get("")
def get_projects():
    with translate_backend_errors("Projects are temporarily unavailable", include_exception=False):
        return repository.list_projects()


@router.post("", status_code=201)
def post_project(body: ProjectCreate):
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Project name cannot be blank")
    with translate_backend_errors("Project could not be created", include_exception=False):
        return repository.create_project(name, body.description.strip())


@router.get("/{project_id}/items")
def get_project_items(project_id: str):
    with translate_backend_errors("Project items are temporarily unavailable", include_exception=False):
        _require_project(project_id)
        return repository.list_items(project_id)


@router.post("/{project_id}/items", status_code=201)
def post_project_item(project_id: str, body: ProjectItemCreate):
    title = body.title.strip()
    if not title:
        raise HTTPException(status_code=422, detail="Saved item title cannot be blank")
    with translate_backend_errors("Item could not be saved", include_exception=False):
        _require_project(project_id)
        return repository.create_item(project_id, body.item_type, title, body.payload)


@router.delete("/{project_id}/items/{item_id}", status_code=200)
def delete_project_item(project_id: str, item_id: str):
    with translate_backend_errors("Item could not be deleted", include_exception=False):
        _require_project(project_id)
        deleted = repository.delete_item(project_id, item_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Item not found")
        return {"status": "success", "deleted_item_id": item_id}

