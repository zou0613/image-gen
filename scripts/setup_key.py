"""验证并保存当前用户的生图密钥（macOS/Linux）。"""
import argparse
import getpass
import os
import shlex
import stat
import subprocess
import sys
import tempfile
import warnings
from pathlib import Path
from check_models import image_models


def read_key_dialog():
    if sys.platform != 'darwin':
        raise RuntimeError('--dialog 仅支持有桌面会话的 macOS。')
    # 系统输入框和 Python 通过私有管道交接；密钥不进入命令参数、终端输出或对话。
    script = '''
set entry to display dialog "粘贴你的 Extroco 生图密钥。输入仅用于本机配置和 Extroco 模型查询。" default answer "" with hidden answer with title "image-gen：配置 Extroco" buttons {"取消", "验证并保存"} default button 2 cancel button 1 giving up after 180
if gave up of entry then error number -1712
return text returned of entry
'''
    try:
        result = subprocess.run(['/usr/bin/osascript', '-e', script], capture_output=True, timeout=185)
    except subprocess.TimeoutExpired:
        raise RuntimeError('密钥输入框已超时，未修改原配置。') from None
    except OSError:
        raise RuntimeError('无法打开 macOS 密钥输入框，未修改原配置。') from None
    if result.returncode:
        if b'(-128)' in result.stderr:
            raise RuntimeError('已取消密钥配置，未修改原配置。')
        if b'(-1712)' in result.stderr:
            raise RuntimeError('密钥输入框已超时，未修改原配置。')
        raise RuntimeError('无法打开 macOS 密钥输入框，未修改原配置。')
    answer = result.stdout[:-1] if result.stdout.endswith(b'\n') else result.stdout
    try:
        return answer.decode('ascii')
    except UnicodeDecodeError:
        raise RuntimeError('密钥格式不正确，请核对复制的值。') from None


def setup(shell, new_key=False, confirmed=False, dialog=False):
    # 密钥文件独立于 Git 项目；启动配置只保存加载语句，不把密钥复制到启动脚本。
    home = Path.home().resolve()
    directory = home / '.config/extroco'
    path = directory / 'image-gen.env'
    rc = ((Path(os.environ.get('ZDOTDIR') or home) / '.zshrc') if shell == 'zsh'
          else home / '.bashrc')
    if not rc.is_absolute() or path.resolve() != path or rc.is_symlink():
        sys.exit('配置路径含链接或不是绝对路径，请手动配置。')
    # 默认复用当前变量。换钥时选择隐藏输入；若终端无法关闭回显，宁可失败也不明文读取。
    current = os.environ.get('EXTROCO_API_KEY', '')
    if dialog:
        key = read_key_dialog()
    elif new_key or not current:
        with warnings.catch_warnings():
            warnings.simplefilter('error', getpass.GetPassWarning)
            key = getpass.getpass('粘贴生图密钥（不回显）：')
    else:
        key = current
    models = image_models(key)  # 验证失败不触碰任何配置
    # 只有候选密钥能查到项目支持的生图模型，才开始处理用户目录。
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directory.stat().st_uid != os.getuid() or directory.stat().st_mode & 0o022:
        sys.exit('配置目录不属于当前用户或允许他人写入，已停止。')
    # 这里保存的是明文 shell 赋值语句，不是加密文件。quote 使特殊字符按字面值加载。
    encoded = ('export EXTROCO_API_KEY=' + shlex.quote(key) + '\n').encode()
    exists = path.exists()
    different = False
    if exists:
        # 只比较当前用户拥有、且组和其他用户无权限的普通文件；不执行其中的内容。
        s = path.stat()
        if not stat.S_ISREG(s.st_mode) or s.st_uid != os.getuid() or s.st_mode & 0o077:
            sys.exit('已有密钥文件不是当前用户的私有普通文件，未修改。')
        with path.open('rb') as f:
            different = f.read(len(encoded) + 1) != encoded
    # 同时检查当前进程与已保存配置：任一个需要被替换，就必须显式确认。
    if (different or (current and current != key)) and not confirmed:
        sys.exit('新密钥已验证。替换会影响其他读取 EXTROCO_API_KEY 的工具；原配置未改。取得用户同意后加 --confirm-replace 重试。')
    line = '[[ ! -r "$HOME/.config/extroco/image-gen.env" ]] || source "$HOME/.config/extroco/image-gen.env"'
    # 只匹配安装助手自己的加载语句，不解析、展示或查找其他变量。
    with rc.open('a+b') as f:
        f.seek(0)
        if not any(row.rstrip(b'\r\n') == line.encode() for row in f):
            f.write(b'\n' + line.encode() + b'\n')
    if different or not exists:
        # 先写同目录私有临时文件，再发布完整内容。已确认替换用原子 replace；首次安装用
        # 硬链接创建目标，避免覆盖恰好由另一个安装进程创建的文件。
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as f:
            tmp = Path(f.name)
            try:
                f.write(encoded)
                f.flush()
                if exists:
                    os.replace(tmp, path)
                else:
                    os.link(tmp, path)  # 不覆盖并发首次安装写入的配置
            finally:
                if tmp.exists():
                    tmp.unlink()
    # 保存不会改变父进程的环境。需要实际运行生图的终端或 Agent 重新加载并验收。
    print('密钥已保存。请在实际生图环境重新加载后运行 check_models.py --check-image。可见模型：', ', '.join(models))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--shell', choices=('bash', 'zsh'), default=Path(os.environ.get('SHELL', '')).name)
    inputs = p.add_mutually_exclusive_group()
    inputs.add_argument('--new-key', action='store_true', help='忽略当前值，通过终端隐藏输入验证候选密钥')
    inputs.add_argument('--dialog', action='store_true', help='打开 macOS 密钥输入框，用户不必操作终端')
    p.add_argument('--confirm-replace', action='store_true', help='仅在用户明确同意影响其他工具后允许替换')
    args = p.parse_args()
    if os.name != 'posix' or args.shell not in ('zsh', 'bash'):
        sys.exit('请选择 macOS/Linux 的 zsh 或 bash，其他环境按安装指南配置。')
    try:
        setup(args.shell, new_key=args.new_key, confirmed=args.confirm_replace, dialog=args.dialog)
    except RuntimeError as exc:
        sys.exit(str(exc))
    except (OSError, EOFError, getpass.GetPassWarning):
        sys.exit('无法安全保存或接收密钥，请在自己的交互式终端运行并检查配置路径权限。')
