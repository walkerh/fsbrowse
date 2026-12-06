"""`ftree`: display a directory tree with permissions and sizes."""

import argparse
import grp
import io
import os
import pwd
import shutil
import stat
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from rich.console import Console
from rich.filesize import decimal as human_size
from rich.text import Text
from rich.tree import Tree

from fsbrowse.scan import Entry, list_dir, make_entry

# Entry points


def main(argv=None):
    args = parse_args(argv)
    console = Console()
    if args.path is None and not sys.stdin.isatty():
        tree = build_stdin_tree(sys.stdin.read().splitlines(), args)
        if tree is None:
            return
    else:
        root = Path(args.path or ".")
        try:
            tree = build_tree(root, args)
        except OSError as e:
            console.print(f"[red]Error:[/red] {e}")
            raise SystemExit(1) from None
    output(console, tree, args.no_pager)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        prog="ftree",
        description="Display directory tree with permissions and sizes.",
        epilog=(
            "When path is omitted and stdin is a pipe, reads paths from stdin "
            "(one per line) and renders them as a tree."
        ),
        add_help=False,
    )
    parser.add_argument("path", nargs="?", default=None, help="Root path (default: .)")
    parser.add_argument(
        "-I",
        "--ignore",
        action="append",
        default=[],
        metavar="GLOB",
        help="Additional glob to hide entirely (repeatable)",
    )
    parser.add_argument(
        "-u", "--user-group", action="store_true", help="Show user and group columns"
    )
    parser.add_argument(
        "-d",
        "--date",
        action="store_true",
        help="Show ISO date and time before object name",
    )
    parser.add_argument(
        "-w",
        "--weekday",
        action="store_true",
        help="Show weekday abbreviation (use alone or with -d)",
    )
    parser.add_argument(
        "-n",
        "--no-pager",
        action="store_true",
        help="Disable paging even when output exceeds terminal height",
    )
    parser.add_argument(
        "-h", "--help", action="help", help="Show this help message and exit"
    )
    return parser.parse_args(argv)


# Tree building


def build_tree(root: Path, args) -> Tree:
    """Tree of `root` on disk. Raises OSError if `root` cannot be stat'ed."""
    root_st = root.lstat()
    tree = Tree(format_label(root, root_st, args, display_name=str(root) + "/"))
    add_children(tree, root, args)
    return tree


def build_stdin_tree(lines, args) -> Tree | None:
    """Tree of the given paths (one per line), or None if there are none."""
    paths = sorted(p.strip() for p in lines if p.strip())
    if not paths:
        return None
    trie = {}
    for path_str in paths:
        node = trie
        for part in Path(path_str).parts:
            node = node.setdefault(part, {})

    if len(trie) == 1:
        root_name = next(iter(trie))
        root_path = Path(root_name)
        try:
            root_label = format_label(
                root_path, root_path.lstat(), args, display_name=root_name + "/"
            )
        except OSError:
            root_label = Text(root_name + "/")
        tree = Tree(root_label)
        add_trie_nodes(tree, trie[root_name], root_path, args)
    else:
        tree = Tree(".")
        add_trie_nodes(tree, trie, Path("."), args)
    return tree


def add_children(tree: Tree, path: Path, args):
    for entry in list_dir(path, extra_globs=args.ignore):
        if entry.hidden == "rule":
            continue
        branch = tree.add(entry_label(entry, args))
        if entry.type == "dir" and not entry.collapsed:
            add_children(branch, entry.path, args)


def add_trie_nodes(node: Tree, trie: dict, parent_path: Path, args):
    for name in sorted(trie, key=str.lower):
        child_path = parent_path / name
        children = trie[name]
        entry = make_entry(child_path)
        if entry is None:
            label = Text(name + ("/" if children else ""))
        else:
            label = entry_label(entry, args)
        branch = node.add(label)
        if children:
            add_trie_nodes(branch, children, child_path, args)


# Labels


def entry_label(entry: Entry, args) -> Text:
    return format_label(
        entry.path, entry.st, args, stub=entry.collapsed, target=entry.symlink_target
    )


def format_label(path, st, args, display_name=None, stub=False, target=None):
    text = Text()
    text.append(stat.filemode(st.st_mode), style="dim")
    text.append("  ")

    if args.user_group:
        text.append(f"{_user_name(st.st_uid):<12}", style="green")
        text.append(f"{_group_name(st.st_gid):<12}", style="green")

    text.append(size_text(st))
    text.append("  ")

    if args.date or args.weekday:
        mtime = datetime.fromtimestamp(st.st_mtime)
        if args.weekday:
            text.append(mtime.strftime("%a"), style="yellow")
            text.append(" ")
        if args.date:
            text.append(mtime.isoformat(), style="yellow")
        text.append("  ")

    is_link = stat.S_ISLNK(st.st_mode)
    is_dir = stat.S_ISDIR(st.st_mode)
    name = display_name or _node_name(path.name, is_link, is_dir)
    text.append(name, style=_name_style(is_link, is_dir, stub))

    if is_link:
        if target is None:
            target = _readlink(path)
        if target is not None:
            text.append(f" -> {target}", style="dim italic")

    return text


def size_text(st) -> Text:
    if stat.S_ISDIR(st.st_mode):
        return Text("         —", style="cyan")
    return Text(f"{human_size(st.st_size):>10}", style="cyan")


def _node_name(name, is_link, is_dir):
    if is_dir and not is_link:
        return name + "/"
    return name


def _name_style(is_link, is_dir, stub):
    if is_link:
        return "italic"
    if stub:
        return "bold blue dim"
    if is_dir:
        return "bold blue"
    return ""


def _user_name(uid):
    try:
        return pwd.getpwuid(uid).pw_name
    except KeyError:
        return str(uid)


def _group_name(gid):
    try:
        return grp.getgrgid(gid).gr_name
    except KeyError:
        return str(gid)


def _readlink(path):
    try:
        return os.readlink(path)
    except OSError:
        return None


# Output and paging


def output(console: Console, tree: Tree, no_pager: bool):
    if sys.stdout.isatty() and not no_pager:
        rendered = render_ansi(console, tree)
        if rendered.count("\n") > console.height:
            pager_cmd = find_pager()
            if pager_cmd:
                page_output(rendered, pager_cmd)
            else:
                sys.stdout.write(rendered)
            return
    console.print(tree)


def render_ansi(console: Console, tree: Tree) -> str:
    buf = io.StringIO()
    Console(file=buf, force_terminal=True, width=console.width).print(tree)
    return buf.getvalue()


def find_pager() -> str | None:
    pager_env = os.environ.get("PAGER")
    if pager_env is not None:
        if not pager_env.strip():
            return None
        parts = pager_env.split()
        base = shutil.which(parts[0])
        if base and os.path.basename(base) == "less" and "-R" not in parts:
            pager_env += " -R"
        return pager_env
    if shutil.which("less"):
        return "less -R"
    if shutil.which("more"):
        return "more"
    return None


def page_output(content: str, pager_cmd: str):
    proc = subprocess.Popen(pager_cmd, shell=True, stdin=subprocess.PIPE)
    try:
        proc.communicate(content.encode())
    except BrokenPipeError:
        pass
