"""Loopback-only MCP clients for independent optional services."""
from contextlib import asynccontextmanager
import os
from urllib.parse import urlsplit

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


def loopback_url(value):
    target = urlsplit(value)
    if (target.scheme != 'http' or target.hostname not in ('127.0.0.1', 'localhost', '::1')
            or target.port is None or target.username or target.password or target.query or target.fragment):
        raise ValueError('MCP sidecar must use an explicit loopback HTTP endpoint')
    return value


@asynccontextmanager
async def session(url, token_env):
    headers = {}
    token = os.environ.get(token_env)
    if token:
        headers['Authorization'] = 'Bearer ' + token
    async with httpx2.AsyncClient(headers=headers, timeout=15, follow_redirects=False, trust_env=False) as http:
        async with streamable_http_client(loopback_url(url), http_client=http) as (read, write, _):
            async with ClientSession(read, write) as client:
                await client.initialize()
                yield client


async def call(client, tool, arguments):
    result = await client.call_tool(tool, arguments, read_timeout_seconds=15)
    if result.is_error:
        raise RuntimeError(f'{tool} failed')
    return result
