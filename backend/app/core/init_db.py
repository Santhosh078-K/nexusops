import logging
import os
import secrets

from sqlalchemy.orm import Session

logger = logging.getLogger("nexusops.bootstrap")

from app.core.security import get_password_hash
from app.models.models import InventoryGroup, User


DEFAULT_GROUPS = [
    ("All Hosts", "All managed computers", "mixed"),
    ("Windows 7", "Legacy Windows 7 workstations", "windows"),
    ("Windows 10", "Windows 10 workstations", "windows"),
    ("Windows 11", "Windows 11 workstations", "windows"),
    ("Ubuntu", "Ubuntu Linux hosts", "linux"),
    ("Debian", "Debian Linux hosts", "linux"),
    ("Linux Servers", "Production and internal Linux servers", "linux"),
    ("Development", "Development and test environments", "mixed"),
    ("Production", "Production infrastructure", "mixed"),
]


def init_db(db: Session) -> None:
    # Seed initial administrator only if NEXUSOPS_BOOTSTRAP_ADMIN_PASSWORD is explicitly provided.
    # Otherwise, the administrator completes one-time setup via POST /api/auth/setup.
    if db.query(User).count() == 0:
        bootstrap_pw = os.environ.get("NEXUSOPS_BOOTSTRAP_ADMIN_PASSWORD")
        if bootstrap_pw:
            admin = User(
                username="admin",
                email="admin@nexusops.local",
                password_hash=get_password_hash(bootstrap_pw),
                role="administrator",
                is_active=True,
            )
            db.add(admin)
        else:
            logger.info("No users found. Complete one-time administrator setup via POST /api/auth/setup.")

    # Seed default inventory groups
    existing_groups = {g.name for g in db.query(InventoryGroup).all()}
    for name, desc, os_type in DEFAULT_GROUPS:
        if name not in existing_groups:
            db.add(
                InventoryGroup(
                    name=name,
                    description=desc,
                    operating_system=os_type,
                )
            )
    db.commit()
