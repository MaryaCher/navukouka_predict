from sqlalchemy import select

from app.db.database import SessionLocal
from app.db.models import User, Role
from app.core.security import hash_password


def create_admin():
    db = SessionLocal()

    try:
        username = input("Введите имя администратора: ").strip()
        password = input("Введите пароль администратора: ").strip()

        if not username:
            print("Ошибка: имя пользователя не может быть пустым.")
            return

        if len(password) < 8:
            print("Ошибка: пароль должен содержать минимум 8 символов.")
            return

        existing_user = db.scalar(
            select(User).where(User.username == username)
        )

        if existing_user:
            print("Пользователь с таким именем уже существует.")
            return

        admin_role = db.scalar(
            select(Role).where(Role.name == "admin")
        )

        if admin_role is None:
            print("Ошибка: роль admin не найдена в базе данных.")
            print("Сначала добавьте роль admin в таблицу roles.")
            return

        admin = User(
            username=username,
            password_hash=hash_password(password),
            role_id=admin_role.id,
            is_active=True,
        )

        db.add(admin)
        db.commit()

        print("\nАдминистратор успешно создан!")
        print(f"ID: {admin.id}")
        print(f"Username: {admin.username}")
        print("Role: admin")

    except Exception as error:
        db.rollback()
        print(f"Ошибка при создании администратора: {error}")

    finally:
        db.close()


if __name__ == "__main__":
    create_admin()