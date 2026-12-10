from sqlalchemy.orm import Session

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
    # Seed default administrator if no users exist
    if db.query(User).count() == 0:
        admin = User(
            username="admin",
            email="admin@nexusops.local",
            password_hash=get_password_hash("admin"),
            role="administrator",
            is_active=True,
        )
        db.add(admin)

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
