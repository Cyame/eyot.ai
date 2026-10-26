"""Preview by default; --apply converts in one transaction via application services."""

import argparse
import asyncio
import json

from app.core.configuration_conversion import convert_configuration
from app.core.db import get_session_factory


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    async with get_session_factory()() as db:
        result = await convert_configuration(db, apply=args.apply)
        if args.apply:
            await db.commit()
        else:
            await db.rollback()
        print(json.dumps(result, ensure_ascii=False))


asyncio.run(main())
