import argparse
import getpass
import sys
import time
from pathlib import Path

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from vstudio.auth import auth_manager


def main():
    parser = argparse.ArgumentParser(description="V-Studio 用户账户管理工具")
    subparsers = parser.add_subparsers(dest="command", help="子命令")

    # create
    create_parser = subparsers.add_parser("create", help="创建新用户")
    create_parser.add_argument("--username", "-u", required=True, help="用户名")
    create_parser.add_argument("--password", "-p", default=None, help="密码（若不指定则通过终端安全隐式输入）")
    create_parser.add_argument("--admin", action="store_true", help="是否设定为管理员权限")

    # list
    subparsers.add_parser("list", help="查看所有用户列表")

    # reset-password
    reset_parser = subparsers.add_parser("reset-password", help="重置用户密码")
    reset_parser.add_argument("--username", "-u", required=True, help="用户名")
    reset_parser.add_argument("--password", "-p", default=None, help="新密码（若不指定则通过终端安全隐式输入）")

    # disable
    disable_parser = subparsers.add_parser("disable", help="禁用指定用户")
    disable_parser.add_argument("--username", "-u", required=True, help="用户名")

    # enable
    enable_parser = subparsers.add_parser("enable", help="启用指定用户")
    enable_parser.add_argument("--username", "-u", required=True, help="用户名")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(1)

    if args.command == "create":
        username = args.username.strip().lower()
        if auth_manager.get_user_by_username(username):
            print(f"❌ 错误: 用户 '{username}' 已经存在。")
            sys.exit(1)

        password = args.password
        if not password:
            password = getpass.getpass(f"请输入用户 '{username}' 的密码: ")
            confirm = getpass.getpass("请再次输入密码以确认: ")
            if password != confirm:
                print("❌ 两次输入的密码不一致。")
                sys.exit(1)

        user = auth_manager.create_user(username=username, password=password, is_admin=args.admin)
        role = "管理员 (Admin)" if user.is_admin else "普通用户 (User)"
        print(f"✅ 用户创建成功: {user.username} [ID: {user.id}, 角色: {role}]")

    elif args.command == "list":
        users = auth_manager.list_users()
        print(f"\n共 {len(users)} 个注册用户:")
        print("─" * 60)
        print(f"{'用户 ID':<16} {'用户名':<16} {'角色':<12} {'状态':<8} {'创建时间'}")
        print("─" * 60)
        for u in users:
            role = "管理员" if u.is_admin else "普通用户"
            status = "正常" if u.is_active else "已禁用"
            created_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(u.created_at))
            print(f"{u.id:<16} {u.username:<16} {role:<12} {status:<8} {created_str}")
        print("─" * 60)

    elif args.command == "reset-password":
        username = args.username.strip().lower()
        user = auth_manager.get_user_by_username(username)
        if not user:
            print(f"❌ 错误: 用户 '{username}' 不存在。")
            sys.exit(1)

        password = args.password
        if not password:
            password = getpass.getpass(f"请输入用户 '{username}' 的新密码: ")
            confirm = getpass.getpass("请再次输入新密码以确认: ")
            if password != confirm:
                print("❌ 两次输入的密码不一致。")
                sys.exit(1)

        auth_manager.reset_password(username, password)
        print(f"✅ 用户 '{username}' 密码已重置，已强制注销该用户所有活跃会话。")

    elif args.command == "disable":
        username = args.username.strip().lower()
        if auth_manager.set_user_active(username, False):
            print(f"✅ 用户 '{username}' 已被成功禁用，已清除其所有活跃会话。")
        else:
            print(f"❌ 用户 '{username}' 不存在。")

    elif args.command == "enable":
        username = args.username.strip().lower()
        if auth_manager.set_user_active(username, True):
            print(f"✅ 用户 '{username}' 已成功重新启用。")
        else:
            print(f"❌ 用户 '{username}' 不存在。")

if __name__ == "__main__":
    main()
