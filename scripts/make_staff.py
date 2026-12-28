"""Creates an administrator and a reviewer for the demo page:  python -m scripts.make_staff"""
from sqlalchemy import create_engine
from rejoinguard.intake.enroll import add_staff
from scripts.local import rejoinguard_url

db = create_engine(rejoinguard_url())
admin, reviewer = (add_staff(db, "t1", role, hours=12) for role in ("ADMIN", "REVIEWER"))
print("Administrator token:", admin)
print("Reviewer token     :", reviewer)
print("They work for 12 hours. Open this link to start the demo page. Do not share it:")
print(f"http://localhost:8000/demo#admin={admin}&reviewer={reviewer}")
