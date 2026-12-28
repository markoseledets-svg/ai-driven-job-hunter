import logging
from datetime import UTC, datetime

from job_hunter.core.exceptions import NotFoundError
from job_hunter.db.models import CandidateProfile
from job_hunter.db.repo.profile_repo import ProfileRepository
from job_hunter.schemas.profile_schemas import (
    PrefilterConfig,
    ProfileResponse,
    ProfileUpdate,
    ProfileUpsert,
)

logger = logging.getLogger(__name__)


class ProfileService:
    def __init__(self, profile_repo: ProfileRepository) -> None:
        self._profile_repo = profile_repo

    async def _get_profile_orm(self) -> CandidateProfile:
        profile = await self._profile_repo.get_profile()
        if not profile:
            raise NotFoundError("Candidate profile not found.")
        return profile

    async def get_profile(self) -> ProfileResponse:
        profile = await self._get_profile_orm()
        return ProfileResponse.model_validate(profile)

    async def upsert_profile(self, profile_data: ProfileUpsert) -> ProfileResponse:
        prefilter_dict = (
            profile_data.prefilter_config.model_dump()
            if profile_data.prefilter_config is not None
            else {}
        )
        existing = await self._profile_repo.get_profile()
        if existing is None:
            profile = self._profile_repo.add(
                resume_text=profile_data.resume_text,
                public_resume_text=profile_data.public_resume_text,
                min_notify_score=profile_data.min_notify_score,
                prefilter_config=prefilter_dict,
            )
            action = "Created"
        else:
            existing.resume_text = profile_data.resume_text
            existing.public_resume_text = profile_data.public_resume_text
            existing.min_notify_score = profile_data.min_notify_score
            existing.prefilter_config = prefilter_dict
            existing.updated_at = datetime.now(UTC)
            profile = existing
            action = "Replaced"

        await self._profile_repo._session.commit()
        await self._profile_repo._session.refresh(profile)
        logger.info("%s candidate profile id=%s", action, profile.id)
        return ProfileResponse.model_validate(profile)

    async def update_profile(self, profile_update_data: ProfileUpdate) -> ProfileResponse:
        profile = await self._get_profile_orm()
        updates = profile_update_data.model_dump(exclude_unset=True)

        if profile_update_data.prefilter_config is not None:
            current = PrefilterConfig.model_validate(profile.prefilter_config).model_dump()
            patch = profile_update_data.prefilter_config.model_dump(exclude_unset=True)
            profile.prefilter_config = {**current, **patch}
            updates.pop("prefilter_config", None)

        for field_name, value in updates.items():
            setattr(profile, field_name, value)

        profile.updated_at = datetime.now(UTC)
        await self._profile_repo._session.commit()
        await self._profile_repo._session.refresh(profile)
        logger.info("Updated candidate profile id=%s", profile.id)
        return ProfileResponse.model_validate(profile)
