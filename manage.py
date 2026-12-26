from app.config import load_env
load_env()
import argparse,getpass
from app import auth
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("action",choices=["create-admin"])
    args=parser.parse_args()
    email=input("Email администратора: ").strip()
    password=getpass.getpass("Пароль (от 10 символов): ")
    if not 10<=len(password)<=128 or password!=getpass.getpass("Повтор пароля: "):raise SystemExit("Пароли не совпали или короткие")
    with auth.db_default().transaction() as c:
        auth.create_user(c,email=email,password=password,role="admin")
    print("Администратор создан.")
if __name__=="__main__":main()
