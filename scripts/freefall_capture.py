"""Read an independently running Freefall desktop and feed TurnCite's OCR gate."""
import argparse
import asyncio
import base64
import os
from urllib.parse import quote

import httpx

from meeting_stack.sidecar import call, session


async def capture(args):
    if not os.environ.get('FREEFALL_MCP_TOKEN'):
        raise RuntimeError('Set the existing Freefall HTTP MCP token locally')
    async with session(args.sidecar, 'FREEFALL_MCP_TOKEN') as freefall:
        if args.act:
            # Only explicit CLI commands can reach this action tool. The
            # independently configured Freefall safety gate remains authoritative.
            result = await call(freefall, 'freefall_act', {'lines': args.act})
            for content in result.content:
                if content.type == 'text':
                    print(content.text)
            return
        url = f'http://127.0.0.1:{args.port}/api/meetings/{quote(args.meeting, safe="")}/visual/screen'
        async with httpx.AsyncClient(timeout=10, trust_env=False, follow_redirects=False) as http:
            while True:
                result = await call(freefall, 'freefall_observe', {})
                picture = next((item for item in result.content if item.type == 'image'
                                and item.mime_type == 'image/jpeg'), None)
                if picture and len(picture.data) <= 1400000:
                    frame = base64.b64decode(picture.data, validate=True)
                    response = await http.post(url, content=frame, headers={'Content-Type': 'image/jpeg',
                        'X-View-Id': 'freefall-sidecar', 'X-Store-Observation': '1'})
                    response.raise_for_status()
                await asyncio.sleep(args.interval)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sidecar', default='http://127.0.0.1:8770/mcp')
    parser.add_argument('--meeting')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--interval', type=float, default=2)
    parser.add_argument('--act', action='append', help='Explicit Freefall command, subject to its own safety gate')
    parser.add_argument('--consent-confirmed', action='store_true', required=True)
    args = parser.parse_args()
    if not args.act and (not args.meeting or not 1 <= args.interval <= 60 or not 1 <= args.port <= 65535):
        parser.error('Capture requires an existing meeting, valid port and a 1–60 second interval')
    asyncio.run(capture(args))


if __name__ == '__main__':
    main()
