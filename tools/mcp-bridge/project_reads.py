"""Bounded project reads and versioned document and workspace writes on Windows."""

from contextlib import ExitStack, contextmanager, suppress
from admission import check_fresh, Expired
import csv
import io
import ctypes
from ctypes import wintypes
from hashlib import sha256
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import tempfile
from threading import Lock

MAX_ENTRIES = 200
MAX_TEXT_BYTES = 256 * 1024
WRITE_TOOL = "write_project_task_document"
FILES_TOOL = "write_project_files"
MAX_FILES = 16
MAX_BATCH_BYTES = 1024 * 1024
FILE_TYPES = {".md", ".txt", ".csv", ".json", ".html", ".css", ".js"}
PROJECT_TOOLS = {
    FILES_TOOL: {
        "description": "Write 1-16 complete UTF-8 files under gemini-workspace/ only. Use relative paths (omit gemini-workspace/), .md .txt .csv .json .html .css .js. Max 256 KiB each, 1 MiB total. Directories are created automatically. Preflight all, then publish individually. Check FILES_WRITTEN or per-file errors including FILES_PARTIAL. Never executes files.",
        "inputSchema": {
            "type": "object", "additionalProperties": False,
            "required": ["project", "files", "operation_id"],
            "properties": {
                "project": {"type": "string", "description": "Absolute approved project root."},
                "files": {"type": "array", "minItems": 1, "maxItems": MAX_FILES, "items": {
                    "type": "object", "additionalProperties": False,
                    "required": ["path", "content", "expected_version"],
                    "properties": {
                        "path": {"type": "string", "description": "Workspace-relative file path, e.g. demo/index.html."},
                        "content": {"type": "string", "description": "Complete text, not a patch."},
                        "expected_version": {"type": "string", "pattern": "^(new|[a-f0-9]{64})$",
                                             "description": "new to create, or the latest read/write version to update."},
                    },
                }},
            },
        },
    },
    "list_project_directory": {
        "description": "List allowed Windows project roots, or list the immediate entries of an absolute directory within one of them.",
        "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "additionalProperties": False},
    },
    "read_project_file": {
        "description": "Read a UTF-8 or BOM-marked UTF-16 text file at an absolute Windows path inside an allowed project.",
        "inputSchema": {
            "type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"], "additionalProperties": False,
        },
    },
    WRITE_TOOL: {
        "description": "Create or update docs/companion/<task_id>.md in an allowed project root. Use 'new' to create, or the version returned by read_project_file to update.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {"type": "string", "description": "Absolute path of the allowed project root."},
                "task_id": {"type": "string", "pattern": "^[a-z0-9][a-z0-9-]{0,63}$"},
                "markdown": {"type": "string", "description": "Full Markdown document, up to 256 KiB in UTF-8."},
                "expected_version": {"type": "string", "description": "'new' or the version from the last successful read or write."},
            },
            "required": ["project", "task_id", "markdown", "expected_version"],
            "additionalProperties": False,
        },
    },
}

FILE_READ_ATTRIBUTES = 0x80
DELETE_ACCESS = 0x10000
GENERIC_READ = 0x80000000
FILE_SHARE_READ = 1
FILE_SHARE_DELETE = 4
OPEN_EXISTING = 3
OPEN_DIRECTORY_OR_REPARSE_POINT = 0x02200000
FILE_TYPE_DISK = 1
FILE_RENAME_INFO_EX = 22
FILE_RENAME_REPLACE_IF_EXISTS = 1
FILE_RENAME_POSIX_SEMANTICS = 2


def invalid_constant(value):
    raise ValueError("Nonstandard JSON constant")


class FileInformation(ctypes.Structure):
    _fields_ = [
        ("attributes", wintypes.DWORD),
        ("creation", wintypes.FILETIME),
        ("access", wintypes.FILETIME),
        ("write", wintypes.FILETIME),
        ("serial", wintypes.DWORD),
        ("size_high", wintypes.DWORD),
        ("size_low", wintypes.DWORD),
        ("links", wintypes.DWORD),
        ("index_high", wintypes.DWORD),
        ("index_low", wintypes.DWORD),
    ]


class RenameInformation(ctypes.Structure):
    _fields_ = [
        ("flags", wintypes.DWORD),
        ("root", wintypes.HANDLE),
        ("length", wintypes.DWORD),
        ("name", wintypes.WCHAR * 1),
    ]


def windows_path(value):
    if not isinstance(value, str) or not value:
        raise ValueError("Supply an absolute local Windows path.")
    path = PureWindowsPath(value)
    if not path.is_absolute() or not re.fullmatch("[A-Za-z]:", path.drive):
        raise ValueError("Supply an absolute local Windows path.")
    for component in path.parts[1:]:
        if (
            component == ".."
            or component.endswith((".", " "))
            or PureWindowsPath(component).is_reserved()
            or re.search(r'[:*?"<>|\x00-\x1f]', component)
        ):
            raise ValueError("The path contains an unsupported component.")
    return path


class ProjectReads:
    def __init__(self, configured_roots, protected_dirs):
        if os.name != "nt":
            raise ValueError("Direct project reads require Windows.")
        roots = json.loads(configured_roots)
        if not isinstance(roots, list) or not roots:
            raise ValueError("MCP_READ_ROOTS must be a nonempty JSON array of project paths.")
        self.approved_roots = tuple(dict.fromkeys(windows_path(root) for root in roots))
        self.protected_dirs = tuple(windows_path(str(path.resolve())) for path in protected_dirs)
        self.write_lock = Lock()
        self.win = ctypes.WinDLL("kernel32", use_last_error=True)
        self.win.CreateFileW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
        ]
        self.win.CreateFileW.restype = wintypes.HANDLE
        self.win.GetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.POINTER(FileInformation)]
        self.win.GetFileInformationByHandle.restype = wintypes.BOOL
        self.win.GetFileType.argtypes = [wintypes.HANDLE]
        self.win.GetFileType.restype = wintypes.DWORD
        self.win.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
        self.win.GetFinalPathNameByHandleW.restype = wintypes.DWORD
        self.win.ReadFile.argtypes = [
            wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID,
        ]
        self.win.ReadFile.restype = wintypes.BOOL
        self.win.SetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
        self.win.SetFileInformationByHandle.restype = wintypes.BOOL
        self.win.CloseHandle.argtypes = [wintypes.HANDLE]
        self.win.CloseHandle.restype = wintypes.BOOL

    def tools(self):
        return [
            {"name": name, **spec, "annotations": {"readOnlyHint": name not in {WRITE_TOOL, FILES_TOOL}, "openWorldHint": False}}
            for name, spec in PROJECT_TOOLS.items()
        ]

    def is_protected(self, path):
        return any(path.is_relative_to(directory) for directory in self.protected_dirs)

    def project_path(self, value, roots):
        path = windows_path(value)
        for root in roots:
            if path.is_relative_to(root):
                # Use the configured spelling of the root even for a case-insensitive input match.
                target = root / path.relative_to(root)
                if not self.is_protected(target):
                    return root, target
        raise ValueError("The path is outside the allowed project directories.")

    @contextmanager
    def pinned(self, path, access, sharing=FILE_SHARE_READ):
        handle = self.win.CreateFileW(
            "\\\\?\\" + str(path), access, sharing, None,
            OPEN_EXISTING, OPEN_DIRECTORY_OR_REPARSE_POINT, None,
        )
        if handle == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            info = FileInformation()
            if self.win.GetFileType(handle) != FILE_TYPE_DISK or not self.win.GetFileInformationByHandle(handle, ctypes.byref(info)):
                raise ValueError("Only ordinary local files and directories are supported.")
            if info.attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError("Links, junctions and filesystem placeholders cannot be opened.")
            yield handle, info
        finally:
            self.win.CloseHandle(handle)

    def verified_path(self, handle):
        final_name = ctypes.create_unicode_buffer(32768)
        count = self.win.GetFinalPathNameByHandleW(handle, final_name, len(final_name), 0)
        if not 0 < count < len(final_name) or not final_name.value.startswith("\\\\?\\"):
            raise ValueError("Could not verify the local path.")
        return windows_path(final_name.value[4:])

    @contextmanager
    def open_target(self, value, roots, directory):
        root, target = self.project_path(value, roots)
        location = PureWindowsPath(target.anchor)
        with ExitStack() as opened:
            # Keep the path components open without write/delete sharing until
            # enumeration or reading finishes, so a component cannot be swapped.
            components = target.parts[1:]
            handle, info = opened.enter_context(self.pinned(location, FILE_READ_ATTRIBUTES))
            for index, component in enumerate(components):
                if not info.attributes & stat.FILE_ATTRIBUTE_DIRECTORY:
                    raise ValueError("A path component is not a directory.")
                location /= component
                access = GENERIC_READ if index == len(components) - 1 and not directory else FILE_READ_ATTRIBUTES
                handle, info = opened.enter_context(self.pinned(location, access))
            verified = self.verified_path(handle)
            if not verified.is_relative_to(root) or self.is_protected(verified):
                raise ValueError("The path is outside the allowed project directories.")
            if bool(info.attributes & stat.FILE_ATTRIBUTE_DIRECTORY) != directory:
                raise ValueError("Expected a directory." if directory else "Expected a file.")
            yield handle, info, verified

    def list_directory(self, arguments, roots):
        if "path" not in arguments:
            return {"roots": [str(path) for path in roots if not self.is_protected(path)]}
        with self.open_target(arguments["path"], roots, directory=True) as (_, _, directory):
            with os.scandir("\\\\?\\" + str(directory)) as entries:
                output = []
                for entry in entries:
                    if self.is_protected(directory / entry.name):
                        continue
                    if len(output) == MAX_ENTRIES:
                        return {"path": str(directory), "entries": output, "truncated": True}
                    if entry.is_symlink() or entry.is_junction():
                        kind = "link"
                    else:
                        kind = "directory" if entry.is_dir(follow_symlinks=False) else "file"
                    output.append({"name": entry.name, "type": kind})
        return {"path": str(directory), "entries": output, "truncated": False}

    def read_text(self, handle, info):
        if info.attributes & stat.FILE_ATTRIBUTE_DIRECTORY:
            raise ValueError("Expected a file.")
        if info.links != 1:
            raise ValueError("Files with multiple hard links cannot be accessed.")
        if (info.size_high << 32 | info.size_low) > MAX_TEXT_BYTES:
            raise ValueError("Text file exceeds the 256 KiB per-call limit.")
        buffer = ctypes.create_string_buffer(MAX_TEXT_BYTES + 1)
        count = wintypes.DWORD()
        if not self.win.ReadFile(handle, buffer, len(buffer), ctypes.byref(count), None):
            raise ctypes.WinError(ctypes.get_last_error())
        if count.value > MAX_TEXT_BYTES:
            raise ValueError("Text file exceeds the 256 KiB per-call limit.")
        raw = buffer.raw[:count.value]
        encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        try:
            content = raw.decode(encoding)
        except UnicodeError as exc:
            raise ValueError("This action supports UTF-8 and BOM-marked UTF-16 text files.") from exc
        if "\x00" in content:
            raise ValueError("Binary files cannot be read by this action.")
        return content, sha256(raw).hexdigest()

    def read_file(self, arguments, roots):
        with self.open_target(arguments.get("path"), roots, directory=False) as (handle, info, path):
            content, version = self.read_text(handle, info)
        return {"path": str(path), "text": content, "version": version}

    @contextmanager
    def task_directory(self, root, create):
        check_fresh()
        with self.open_target(str(root), (root,), directory=True) as (_, _, project):
            docs = project / "docs"
            if create:
                with suppress(FileExistsError):
                    check_fresh()
                    os.mkdir("\\\\?\\" + str(docs))
            with self.open_target(str(docs), (root,), directory=True) as (_, _, docs):
                if docs != project / "docs":
                    raise ValueError("The project docs path could not be verified.")
                tasks = docs / "companion"
                if create:
                    with suppress(FileExistsError):
                        check_fresh()
                        os.mkdir("\\\\?\\" + str(tasks))
                with self.open_target(str(tasks), (root,), directory=True) as (_, _, verified):
                    if verified != docs / "companion":
                        raise ValueError("The task document directory could not be verified.")
                    yield verified

    def write_task_document(self, arguments, roots):
        project = windows_path(arguments.get("project"))
        root = next((root for root in roots if root == project), None)
        if root is None or self.is_protected(root):
            raise ValueError("Select an allowed project root.")
        task_id = arguments.get("task_id")
        if not isinstance(task_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", task_id):
            raise ValueError("Use a task ID of 1 to 64 lowercase letters, digits or hyphens.")
        version = arguments.get("expected_version")
        if not isinstance(version, str) or (version != "new" and not re.fullmatch(r"[a-f0-9]{64}", version)):
            raise ValueError("Supply 'new' or the version returned by reading the document.")
        markdown = arguments.get("markdown")
        if not isinstance(markdown, str) or not markdown.strip() or "\x00" in markdown:
            raise ValueError("Supply nonempty Markdown text.")
        data = markdown.encode("utf-8")
        if len(data) > MAX_TEXT_BYTES:
            raise ValueError("Task document exceeds the 256 KiB per-call limit.")
        filename = f"{task_id}.md"
        windows_path(str(root / filename))  # Reject Windows device names before creating directories.
        with self.write_lock, self.task_directory(root, create=version == "new") as directory:
            target = directory / filename
            if self.is_protected(target):
                raise ValueError("This path is reserved for bridge configuration.")
            self.publish_task_document(target, version, data)
        return {"path": str(target), "version": sha256(data).hexdigest(), "created": version == "new"}

    def publish_task_document(self, target, version, data):
        destination = "\\\\?\\" + str(target)
        with tempfile.NamedTemporaryFile(dir="\\\\?\\" + str(target.parent), prefix=".companion-", delete=False) as staged:
            staging_path = staged.name
            published = False
            try:
                staged.write(data)
                staged.flush()
                os.fsync(staged.fileno())
                staged.close()
                if version == "new":
                    try:
                        check_fresh()
                        os.rename(staging_path, destination)
                    except FileExistsError as exc:
                        raise ValueError("File already exists. Read it to obtain its version.") from exc
                else:
                    with self.pinned(target, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_DELETE) as (handle, info):
                        if self.verified_path(handle) != target or self.read_text(handle, info)[1] != version:
                            raise ValueError("File changed. Read it again before updating.")
                        # Hold the original open without write sharing. Check the current
                        # name as well for editors that publish by replacing the file.
                        with self.pinned(target, FILE_READ_ATTRIBUTES, FILE_SHARE_READ | FILE_SHARE_DELETE) as (_, current):
                            if (current.serial, current.index_high, current.index_low) != (info.serial, info.index_high, info.index_low):
                                raise ValueError("File changed. Read it again before updating.")
                            self.replace_task_document(staging_path, destination)
                published = True
            finally:
                staged.close()
                if not published:
                    with suppress(FileNotFoundError):
                        os.unlink(staging_path)

    def replace_task_document(self, staging_path, destination):
        # The ordinary Win32 replacement used by os.replace rejects an open
        # target. The extended rename keeps already-open readers on the old file.
        name = destination.encode("utf-16-le")
        size = RenameInformation.name.offset + len(name) + ctypes.sizeof(wintypes.WCHAR)
        buffer = ctypes.create_string_buffer(size)
        rename = RenameInformation.from_buffer(buffer)
        rename.flags = FILE_RENAME_REPLACE_IF_EXISTS | FILE_RENAME_POSIX_SEMANTICS
        rename.length = len(name)
        ctypes.memmove(ctypes.addressof(buffer) + RenameInformation.name.offset, name, len(name))
        with self.pinned(windows_path(staging_path[4:]), DELETE_ACCESS | FILE_READ_ATTRIBUTES,
                         FILE_SHARE_READ | FILE_SHARE_DELETE) as (handle, _):
            check_fresh()
            if not self.win.SetFileInformationByHandle(handle, FILE_RENAME_INFO_EX, buffer, size):
                raise ctypes.WinError(ctypes.get_last_error())

    def workspace_plan(self, arguments, roots):
        project = windows_path(arguments.get("project"))
        root = next((r for r in roots if r == project and r in self.approved_roots), None)
        if root is None or self.is_protected(root):
            raise ValueError("Select an allowed project root.")
        files = arguments.get("files")
        if not isinstance(files, list) or not 1 <= len(files) <= MAX_FILES:
            raise ValueError("Supply 1 to 16 files.")
        plan = []
        total = 0
        for index, item in enumerate(files):
            if not isinstance(item, dict) or set(item) != {"path", "content", "expected_version"}:
                raise ValueError(f"Invalid file fields at index {index}.")
            path, content, version = (item[k] for k in ("path", "content", "expected_version"))
            if not isinstance(path, str) or not 1 <= len(path) <= 512:
                raise ValueError("Supply a workspace-relative file path.")
            parts = path.replace("\\", "/").split("/")
            if (len(parts) > 16 or any(not part or part.startswith(".") or ":" in part or "~" in part for part in parts)
                    or parts[0].casefold() == "gemini-workspace" or PureWindowsPath(path).drive):
                raise ValueError("Use relative paths without hidden, alias or traversal components.")
            target = windows_path(str(root / "gemini-workspace" / PureWindowsPath(*parts)))
            if (not target.is_relative_to(root / "gemini-workspace") or self.is_protected(target)
                    or target.suffix.lower() not in FILE_TYPES):
                raise ValueError("Invalid workspace destination or file type.")
            if any(target.is_relative_to(t) or t.is_relative_to(target) for t, _, _ in plan):
                raise ValueError("Duplicate or overlapping file paths.")
            if not isinstance(version, str) or not re.fullmatch(r"new|[a-f0-9]{64}", version):
                raise ValueError("Supply new or the SHA-256 version for every file.")
            if not isinstance(content, str) or "\x00" in content:
                raise ValueError("Supply UTF-8 text without NUL bytes.")
            data = content.encode("utf-8")
            total += len(data)
            if len(data) > MAX_TEXT_BYTES or total > MAX_BATCH_BYTES:
                raise ValueError("Limit: 256 KiB per file and 1 MiB per batch.")
            if target.suffix.lower() == ".json":
                try:
                    json.loads(content, parse_constant=invalid_constant)
                except (ValueError, RecursionError) as exc:
                    raise ValueError(f"Invalid JSON at index {index}.") from exc
            if target.suffix.lower() == ".csv":
                try:
                    for _ in csv.reader(io.StringIO(content, newline=""), strict=True):
                        pass
                except csv.Error as exc:
                    raise ValueError(f"Invalid CSV at index {index}.") from exc
            plan.append((target, version, data))
        return root, plan

    @contextmanager
    def workspace_parent(self, root, target, create):
        with ExitStack() as stack:
            _, _, current = stack.enter_context(self.open_target(str(root), (root,), directory=True))
            if current != root:
                raise ValueError("Unverified project root.")
            for component in target.parent.relative_to(root).parts:
                current /= component
                if self.is_protected(current):
                    raise ValueError("Protected directory.")
                if create:
                    with suppress(FileExistsError):
                        check_fresh()
                        os.mkdir("\\\\?\\" + str(current))
                handle, info = stack.enter_context(self.pinned(current, FILE_READ_ATTRIBUTES))
                if not info.attributes & stat.FILE_ATTRIBUTE_DIRECTORY or self.verified_path(handle) != current:
                    raise ValueError("Unverified workspace directory.")
            yield

    def check_workspace_file(self, root, target, version):
        try:
            with self.workspace_parent(root, target, False):
                with self.pinned(target, GENERIC_READ) as (handle, info):
                    if version == "new":
                        raise ValueError("File already exists. Read its version before updating.")
                    if self.verified_path(handle) != target or self.read_text(handle, info)[1] != version:
                        raise ValueError("Version conflict. Read the current file before updating.")
        except FileNotFoundError:
            if version != "new":
                raise ValueError("Version conflict. File does not exist.")

    def write_workspace_files(self, arguments, roots):
        root, plan = self.workspace_plan(arguments, roots)
        results = [{"path": str(t), "status": "not_attempted"} for t, _, _ in plan]
        written = 0
        with self.write_lock:
            check_fresh()
            try:
                for index, (target, version, _) in enumerate(plan):
                    self.check_workspace_file(root, target, version)
                for index, (target, version, data) in enumerate(plan):
                    check_fresh()
                    with self.workspace_parent(root, target, version == "new"):
                        self.publish_task_document(target, version, data)
                    results[index].update(status="written", version=sha256(data).hexdigest(),
                                          created=version == "new", bytes=len(data))
                    written += 1
            except Expired:
                if not written:
                    raise
                results[index].update(status="failed", error="OPERATION_EXPIRED")
            except (ValueError, OSError) as exc:
                results[index].update(status="failed", error=str(exc) if isinstance(exc, ValueError)
                                      else "File unavailable, locked or not writable.")
        return {"files": results, "written": written, "total": len(plan)}

    def call(self, name, arguments, roots):
        try:
            if not isinstance(arguments, dict) or arguments.keys() - PROJECT_TOOLS[name]["inputSchema"]["properties"].keys():
                raise ValueError("Unexpected arguments for this project tool.")
            if name == FILES_TOOL:
                result = self.write_workspace_files(arguments, roots)
                return {"isError": result["written"] != result["total"],
                        "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]}
            if name == WRITE_TOOL:
                result = self.write_task_document(arguments, roots)
            elif name == "list_project_directory":
                result = self.list_directory(arguments, roots)
            else:
                result = self.read_file(arguments, roots)
            return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]}
        except ValueError as exc:
            message = str(exc)
        except OSError:
            message = "The local file or directory could not be opened. Check that it exists and is not in use."
        return {"isError": True, "content": [{"type": "text", "text": message}]}
