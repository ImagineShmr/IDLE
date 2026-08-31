from __future__ import annotations

from idle_engine.cli_installer import (
    generate_bash_profile_block,
    generate_bash_script,
    generate_cmd_script,
    generate_ps_profile_block,
    get_bin_dir,
    get_idle_root,
    is_cli_installed,
)


def test_cli_script_generation():
    root = get_idle_root()
    cmd_str = generate_cmd_script(root)
    assert "idle_engine.main" in cmd_str
    assert str(root) in cmd_str

    bash_str = generate_bash_script(root)
    assert "idle_engine.main" in bash_str

    bash_block = generate_bash_profile_block(root)
    assert "alias idle=" in bash_block
    assert "alias idlex=" in bash_block

    ps_str = generate_ps_profile_block(root)
    assert "function idle" in ps_str
    assert "function start-idle" in ps_str
    assert "function idlex" in ps_str
    assert "function idle-engine" in ps_str


def test_is_cli_installed():
    from idle_engine.cli_installer import install_cli_tools
    install_cli_tools()
    assert is_cli_installed() is True
    bin_dir = get_bin_dir()
    assert (bin_dir / "idle.cmd").exists()
    assert (bin_dir / "start-idle.cmd").exists()
    assert (bin_dir / "idlex.cmd").exists()
    assert (bin_dir / "idle-engine.cmd").exists()
