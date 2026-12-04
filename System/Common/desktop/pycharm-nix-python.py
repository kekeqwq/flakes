"""Apply the shared PyCharm SDK and appearance settings to local XML."""

import argparse
import hashlib
import os
import re
import subprocess
import sys
import tempfile
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import BadZipFile, ZipFile

HOME = Path.home().resolve()
SDK = "Nix Python"
SDK_TYPE = "Python SDK"
CATPPUCCIN = "com.github.catppuccin.jetbrains"
CATPPUCCIN_THEMES = {
    "light": "com.github.catppuccin.latte.jetbrains",
    "dark": "com.github.catppuccin.mocha.jetbrains",
}
PYTHON = "/run/current-system/sw/bin/python3"
BACKUPS = (
    Path(os.environ.get("XDG_STATE_HOME", HOME / ".local/state")) / "pycharm-nix-python"
)


def child(parent, tag, **attrs):
    for node in parent.findall(tag):
        if all(node.get(key) == value for key, value in attrs.items()):
            return node
    return ET.SubElement(parent, tag, attrs)


def update(path, root_tag, transform):
    if path.is_symlink() or not path.resolve().is_relative_to(HOME):
        print(
            f"PyCharm: skipping non-local or symlinked settings {path}", file=sys.stderr
        )
        return
    original = path.read_bytes() if path.is_file() else None
    root = ET.fromstring(original) if original else ET.Element(root_tag)
    if root.tag != root_tag:
        raise ValueError(f"Unexpected XML root in {path}: {root.tag}")
    ET.indent(root)
    before = ET.tostring(root)
    transform(root)
    ET.indent(root)
    if ET.tostring(root) == before:
        return
    if original:
        BACKUPS.mkdir(mode=0o700, parents=True, exist_ok=True)
        digest = hashlib.sha256(os.fsencode(path) + b"\0" + original).hexdigest()[:20]
        backup = BACKUPS / f"{digest}-{path.name}"
        if not backup.exists():
            with backup.open("xb") as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(original)
            print(f"PyCharm backup: {path} -> {backup}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(ET.tostring(root, encoding="utf-8") + b"\n")
            stream.close()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
    print(f"PyCharm Nix SDK: {path}")


def settings_xml(path):
    return ET.parse(path).getroot() if path.is_file() else ET.Element("application")


def python_sdks(root):
    return [
        node
        for node in root.findall("./component[@name='ProjectJdkTable']/jdk")
        if node.find("type[@value='Python SDK']") is not None
    ]


def set_sdk(root):
    table = child(root, "component", name="ProjectJdkTable")
    existing = python_sdks(root)
    if len(existing) == 1 and existing[0].find("name[@value='Nix Python']") is not None:
        sdk = existing[0]
    else:
        for old in existing:
            table.remove(old)
        sdk = ET.SubElement(table, "jdk", version="2")
    flavor = "MacPythonSdkFlavor" if sys.platform == "darwin" else "UnixPythonSdkFlavor"
    for key, value in (
        ("name", SDK),
        ("type", SDK_TYPE),
        ("version", f"Python {sys.version.split()[0]}"),
        ("homePath", PYTHON),
    ):
        child(sdk, key).set("value", value)
    roots = child(sdk, "roots")
    paths = child(child(roots, "classPath"), "root", type="composite")
    paths.clear()
    paths.set("type", "composite")
    for url in [
        "file://$APPLICATION_HOME_DIR$/plugins/python-ce/helpers/py3only",
        *(Path(p).as_uri() for p in sys.path if p and Path(p).is_dir()),
        "file://$APPLICATION_HOME_DIR$/plugins/python-ce/helpers/typeshed/stdlib",
    ]:
        ET.SubElement(paths, "root", url=url, type="simple")
    child(child(roots, "sourcePath"), "root", type="composite")
    additional = child(sdk, "additional")
    additional.set("SDK_UUID", str(uuid.uuid5(uuid.NAMESPACE_URL, PYTHON)))
    child(additional, "setting", name="FLAVOR_ID").set("value", flavor)
    child(additional, "setting", name="FLAVOR_DATA").set("value", "{}")


def set_interpreters(root):
    provided = child(
        child(root, "component", name="SystemPythonService"),
        "option",
        name="userProvidedPythons",
    )
    provided[:] = [ET.Element("list")]
    ET.SubElement(provided[0], "option", value=PYTHON)


def set_sdk_preference(root):
    settings = child(root, "component", name="PySdkSettings")
    child(settings, "option", name="PREFERRED_VIRTUALENV_BASE_SDK").set("value", PYTHON)


def set_project_sdk(root):
    component = child(root, "component", name="ProjectRootManager")
    if component.get("project-jdk-type") in (None, SDK_TYPE):
        component.attrib.update(
            {"version": "2", "project-jdk-name": SDK, "project-jdk-type": SDK_TYPE}
        )


def set_defaults(root):
    set_project_sdk(
        child(child(root, "component", name="ProjectManager"), "defaultProject")
    )


def set_options(root, component, **options):
    settings = child(root, "component", name=component)
    for name, value in options.items():
        child(settings, "option", name=name).set("value", value)


def set_themes(root):
    manager = child(root, "component", name="LafManager")
    manager.set("autodetect", "true")
    for mode, theme in CATPPUCCIN_THEMES.items():
        child(manager, f"preferred-{mode}-laf").set("themeId", theme)
    # Leave the active theme and editor color scheme to native OS detection.


def catppuccin_available(plugins, config):
    disabled = config / "disabled_plugins.txt"
    if disabled.is_file() and CATPPUCCIN in disabled.read_text().splitlines():
        return False
    # Marketplace plugins are installed as plugin directories containing JARs.
    # Detect by plugin ID rather than a localized display name or version.
    for jar in plugins.glob("*/lib/*.jar"):
        try:
            with ZipFile(jar) as archive:
                plugin = ET.fromstring(archive.read("META-INF/plugin.xml"))
        except (OSError, BadZipFile, KeyError, ET.ParseError):
            continue
        if plugin.findtext("id") == CATPPUCCIN:
            provided = {node.get("id") for node in plugin.iter("themeProvider")}
            return all(theme in provided for theme in CATPPUCCIN_THEMES.values())
    return False


def set_appearance(config, plugins, font_family):
    options = config / "options"
    update(
        options / "ui.lnf.xml", "application",
        lambda root: set_options(root, "UISettings", UI_DENSITY="COMPACT"),
    )
    update(
        options / "other.xml", "application",
        lambda root: set_options(
            root, "NotRoamableUiSettings",
            fontFace=font_family, fontSize="13.0", overrideLafFonts="true",
        ),
    )
    update(
        options / "editor-font.xml", "application",
        lambda root: set_options(
            root, "DefaultFont", VERSION="1", FONT_FAMILY=font_family,
            FONT_SIZE="15", FONT_SIZE_2D="15.0",
        ),
    )
    if catppuccin_available(plugins, config):
        update(options / "laf.xml", "application", set_themes)
    else:
        print("PyCharm: install or enable Catppuccin Theme in Marketplace, then quit PyCharm and run pycharm-nix-python to set the theme preferences.")


def set_module_sdk(root):
    for entry in root.findall(
        "./component[@name='NewModuleRootManager']/orderEntry[@type='jdk']"
    ):
        if entry.get("jdkType") == SDK_TYPE:
            entry.set("jdkName", SDK)


def local_project(value):
    path = Path(value.replace("$USER_HOME$", str(HOME))).expanduser()
    if not path.is_absolute():
        return None
    path = path.resolve()
    return (
        path if path != HOME and path.is_relative_to(HOME) and path.is_dir() else None
    )


def discover_projects(options):
    recent = settings_xml(options / "recentProjects.xml")
    table = settings_xml(options / "jdk.table.xml")
    candidates = [entry.get("key", "") for entry in recent.findall(".//map/entry")]
    for sdk in python_sdks(table):
        additional = sdk.find("additional")
        if additional is not None:
            candidates.extend(
                additional.get(attr, "")
                for attr in ("ASSOCIATED_PROJECT_PATH", "WORKING_DIRECTORY")
            )
    return {
        path
        for value in candidates
        if (path := local_project(value)) and (path / ".idea").is_dir()
    }


def configure_project(path):
    idea = path / ".idea"
    update(idea / "misc.xml", "project", set_project_sdk)
    # PyCharm may pin the interpreter on the module as well as the project.
    for module in sorted({*idea.glob("*.iml"), *path.glob("*.iml")}):
        update(module, "module", set_module_sdk)


def pycharm_running(ps):
    processes = subprocess.check_output([ps, "-ax", "-o", "command="], text=True)
    return any(
        re.match(r"^\s*(?:\S*/)?(?:pycharm(?:64)?(?:\.sh)?)(?:\s|$)", line)
        or re.search(
            r"^\s*\S*(?:/PyCharm\.app/Contents/MacOS/pycharm|/jbr/bin/java.* -Didea\.platform\.prefix=PyCharm)(?:\s|$)",
            line,
        )
        for line in processes.splitlines()
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ide-version", required=True)
    parser.add_argument("--ps", type=Path, required=True)
    parser.add_argument("--font-family", required=True)
    parser.add_argument(
        "projects", nargs="*", help="additional local project directories to configure"
    )
    args = parser.parse_args()
    if not re.fullmatch(r"\d{4}\.\d+", args.ide_version):
        parser.error("expected PyCharm major.minor version")
    if not args.ps.is_absolute():
        parser.error("expected an absolute ps path")
    if pycharm_running(args.ps):
        print(
            "PyCharm is running; quit it and run pycharm-nix-python to apply the managed settings."
        )
        return
    config = (
        HOME / "Library/Application Support"
        if sys.platform == "darwin"
        else Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config"))
    )
    profile = f"PyCharm{args.ide_version}"
    config = config / "JetBrains" / profile
    plugins = (
        config / "plugins"
        if sys.platform == "darwin"
        else Path(os.environ.get("XDG_DATA_HOME", HOME / ".local/share"))
        / "JetBrains" / profile
    )
    options = config / "options"
    projects = discover_projects(options)
    for value in args.projects:
        if (path := local_project(str(Path(value).expanduser().absolute()))) is None:
            parser.error(f"expected a project directory under your home: {value}")
        projects.add(path)
    update(options / "jdk.table.xml", "application", set_sdk)
    update(options / "systemPythonService.xml", "application", set_interpreters)
    update(options / "pySdk.xml", "application", set_sdk_preference)
    update(options / "project.default.xml", "application", set_defaults)
    set_appearance(config, plugins, args.font_family)
    for path in sorted(projects):
        configure_project(path)


if __name__ == "__main__":
    main()
