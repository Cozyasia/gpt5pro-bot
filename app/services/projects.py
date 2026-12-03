from sqlalchemy import select

from app.db import Database
from app.models import Project


class OwnershipError(PermissionError):
    """Raised when a user attempts to access another user's resource."""


class ProjectService:
    def __init__(self, db: Database):
        self.db = db

    def create_project(self, user_id: int, name: str) -> Project:
        normalized = name.strip()
        if not normalized:
            raise ValueError("Project name is required")
        project = Project(user_id=user_id, name=normalized)
        with self.db.session() as session:
            session.add(project)
            session.flush()
        return project

    def list_projects(self, user_id: int) -> list[Project]:
        with self.db.session() as session:
            return list(
                session.scalars(
                    select(Project)
                    .where(Project.user_id == user_id)
                    .order_by(Project.created_at, Project.id)
                )
            )

    def get_project(self, user_id: int, project_id: str) -> Project:
        with self.db.session() as session:
            project = session.get(Project, project_id)
            if project is None or project.user_id != user_id:
                raise OwnershipError("Project is not available for this user")
            return project
