from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.photos.repository import PhotoRepository, SqlPhotoRepository


def get_photos(db: Annotated[AsyncSession, Depends(get_db)]) -> PhotoRepository:
    return SqlPhotoRepository(db)


Photos = Annotated[PhotoRepository, Depends(get_photos)]
