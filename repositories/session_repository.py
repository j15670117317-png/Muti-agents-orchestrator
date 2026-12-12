from pathlib import Path


class SessionRepository:
    DEFAULT_STOR_PATH = 'user_memory'
    DEFAULT_SESSION_ID = 'default_session'
    def __init__(self):
        current_path = Path(__file__).resolve()

        project_dir = current_path.parent

        self.store_path = project_dir / self.DEFAULT_STOR_PATH

    def save_session(self, user_id:str,session_id:str,data):
        session_id = session_id if session_id  else self.DEFAULT_SESSION_ID

        file_path = self._get_session_dir(user_id, session_id)

        if not file_path.parent.exists():
            file_path.parent.mkdir(parents=True, exist_ok=True)

        with open(file_path, 'w', encoding='utf-8') as f:
            f.write(data)

    def load_session(self, user_id:str,session_id:str):
        session_id = session_id if session_id else self.DEFAULT_SESSION_ID

        file_path = self._get_session_dir(user_id, session_id)

        if not file_path.parent.exists():
            return None

        with open(file_path, 'r', encoding='utf-8') as f:
            data = f.read()
        return data
    def _get_session_dir(self, user_id, session_id):
        return self.store_path / user_id / f'{session_id}.json'


session_repository = SessionRepository()