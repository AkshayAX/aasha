"""Demo identities shared by user-service and issue-service seeds (fictional people)."""
import uuid

DEMO_USERS = [
    {"id": uuid.UUID("00000000-0000-4000-8000-000000000001"), "phone": "+919000000001",
     "real_name": "Demo Citizen One", "nickname": "kengeri_kavya", "language": "kn", "admin": True},
    {"id": uuid.UUID("00000000-0000-4000-8000-000000000002"), "phone": "+919000000002",
     "real_name": "Demo Citizen Two", "nickname": "ravi_rides", "language": "en"},
    {"id": uuid.UUID("00000000-0000-4000-8000-000000000003"), "phone": "+919000000003",
     "real_name": "Demo Citizen Three", "nickname": "jayanagar_jyothi", "language": "kn"},
    {"id": uuid.UUID("00000000-0000-4000-8000-000000000004"), "phone": "+919000000004",
     "real_name": "Demo Citizen Four", "nickname": "whitefield_wasim", "language": "en"},
]
