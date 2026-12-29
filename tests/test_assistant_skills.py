"""The guides, as assistants of every kind get them."""

import asyncio
import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Literal, get_args

import pytest
import yaml
from mcp import Client
from mcp.extensions.skills.client import SkillsClientExtension
from mcp_types import TextContent, TextResourceContents

from acousticurve.assistant import server
from acousticurve.settings import Settings, save_settings

type Mode = Literal["auto", "legacy", "2026-07-28"]

NAMES: tuple[str, ...] = get_args(server.Guide)
SKILLS = Path(server.__file__).with_name("skills") / "acousticurve"


def text_of(name: str) -> str:
    return (SKILLS / name / "SKILL.md").read_text("utf-8")


def uri_of(name: str) -> str:
    return f"skill://acousticurve/{name}/SKILL.md"


def talk[T](
    folder: Path,
    mode: Mode,
    work: Callable[[Client], Awaitable[T]],
) -> T:
    async def run() -> T:
        extensions = [SkillsClientExtension()]
        made = server.make_server(folder, lambda _: None)
        async with Client(made, mode=mode, extensions=extensions) as client:
            return await work(client)

    return asyncio.run(run())


def test_there_is_a_guide_for_each_name() -> None:
    assert {folder.name for folder in SKILLS.iterdir()} == {*NAMES}


@pytest.mark.parametrize("name", NAMES)
def test_a_guide_is_a_valid_skill_that_names_only_real_tools(
    name: str, tmp_path: Path
) -> None:
    text = text_of(name)
    _, front, body = text.split("---\n", 2)
    about = yaml.safe_load(front)
    assert about["name"] == name
    assert about["description"].startswith("Use when")
    assert len(about["description"]) <= 1024
    listed = talk(tmp_path, "2026-07-28", lambda client: client.list_tools()).tools
    tools = {tool.name for tool in listed}
    verbs = r"(?:get|list|read|request|withdraw|stop)"
    named = {*re.findall(rf"`({verbs}_\w+)`", body)}
    assert named and named <= tools


def test_a_client_that_knows_skills_gets_them_with_their_digests(
    tmp_path: Path,
) -> None:
    async def fetch(client: Client) -> dict[str, bytes]:
        skills = client.extension(SkillsClientExtension)
        listed = (await skills.list_skills()).skills
        # It compares each file with the size and digest in the list.
        return {s.uri: (await skills.read_file(s)).content for s in listed}

    found = talk(tmp_path, "auto", fetch)
    assert found == {uri_of(name): text_of(name).encode() for name in NAMES}


@pytest.mark.parametrize("mode", ["2026-07-28", "legacy"])
def test_the_others_get_them_as_resources(tmp_path: Path, mode: Mode) -> None:
    async def fetch(client: Client) -> dict[str, str]:
        found: dict[str, str] = {}
        for resource in (await client.list_resources()).resources:
            read = await client.read_resource(resource.uri)
            (content,) = read.contents
            assert isinstance(content, TextResourceContents)
            found[resource.uri] = content.text
        return found

    found = talk(tmp_path, mode, fetch)
    assert found == {uri_of(name): text_of(name) for name in NAMES}


@pytest.mark.parametrize("mode", ["2026-07-28", "legacy"])
def test_and_a_tool_returns_them(tmp_path: Path, mode: Mode) -> None:
    save_settings(Settings(assistants=True), tmp_path / "settings.json")
    for name in NAMES:
        given = {"name": name}
        result = talk(tmp_path, mode, lambda c, g=given: c.call_tool("read_guide", g))
        (content,) = result.content
        assert isinstance(content, TextContent) and content.text == text_of(name)
