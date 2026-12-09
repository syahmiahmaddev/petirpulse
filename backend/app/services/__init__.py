"""Business services for the core API (AI_CODING_RULES section 6).

Routers parse and validate requests; everything that decides or stores lives in
``backend/app/services``. Each service takes a SQLAlchemy session and commits at
the end of one logical operation.
"""
