"""가짜 시크릿·개인정보 생성기. 형식만 실제와 같고 값은 전부 난수다 — 실제 키를 절대 넣지 않는다."""
from __future__ import annotations

import base64
import json
import random
import string
import uuid

from faker import Faker

ALNUM = string.ascii_letters + string.digits
B32 = string.ascii_uppercase + "234567"
HEX = "0123456789abcdef"


class Fakes:
    def __init__(self, seed: int | None = None):
        self.r = random.Random(seed)
        self.ko = Faker("ko_KR")
        self.en = Faker("en_US")
        if seed is not None:
            self.ko.seed_instance(seed)
            self.en.seed_instance(seed + 1)

    def _s(self, alphabet: str, n: int) -> str:
        return "".join(self.r.choice(alphabet) for _ in range(n))

    # ---- SECRET ----
    def aws_access_key(self) -> str:
        return "AKIA" + self._s(B32, 16)

    def aws_secret_key(self) -> str:
        return self._s(ALNUM + "+/", 40)

    def github_pat(self) -> str:
        return "ghp_" + self._s(ALNUM, 36)

    def slack_token(self) -> str:
        return f"xoxb-{self._s(string.digits, 12)}-{self._s(string.digits, 13)}-{self._s(ALNUM, 24)}"

    def stripe_key(self) -> str:
        return "sk_live_" + self._s(ALNUM, 24)

    def google_api_key(self) -> str:
        return "AIza" + self._s(ALNUM + "-_", 35)

    def generic_hex_key(self) -> str:
        return self._s(HEX, self.r.choice((32, 40, 64)))

    def jwt(self) -> str:
        def enc(obj) -> str:
            return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")
        header = enc({"alg": "HS256", "typ": "JWT"})
        payload = enc({"sub": self._s(string.digits, 10), "name": self.en.user_name(), "iat": 1700000000})
        return f"{header}.{payload}.{self._s(ALNUM + '-_', 43)}"

    def bearer_token(self) -> str:
        return self._s(ALNUM + "-_", self.r.randint(32, 48))

    def password(self) -> str:
        """무형식 비밀번호: 사전 단어 + 숫자 + 기호. 정규식·엔트로피로는 못 잡는 부류."""
        words = ("summer", "winter", "dragon", "coffee", "seoul", "tiger", "bluesky", "gksrmf", "qwer", "master",
                 "korea", "admin", "hello", "sarang", "busan")
        w = self.r.choice(words)
        w = w.capitalize() if self.r.random() < 0.4 else w
        return f"{w}{self.r.choice(('', '_', '@'))}{self.r.randint(1, 2030)}{self.r.choice(('!', '!!', '#', '$', '', '*'))}"

    def connection_string(self) -> str:
        scheme = self.r.choice(("postgresql", "mysql", "mongodb+srv", "redis", "amqp"))
        host = self.r.choice(("db.internal", "10.0.3.17", "prod-db.cluster.local", "cache.svc"))
        return f"{scheme}://{self.en.user_name()}:{self.password()}@{host}:{self.r.choice((5432, 3306, 27017, 6379))}/app"

    def private_key_lines(self, n_lines: int = 4) -> list[str]:
        kind = self.r.choice(("RSA ", "EC ", "OPENSSH ", ""))
        body = [self._s(ALNUM + "+/", 64) for _ in range(n_lines)]
        return [f"-----BEGIN {kind}PRIVATE KEY-----", *body, f"-----END {kind}PRIVATE KEY-----"]

    # ---- PII ----
    def name(self) -> str:
        return self.ko.name()

    def address(self) -> str:
        return self.ko.road_address()

    def phone(self) -> str:
        a, b = self._s(string.digits, 4), self._s(string.digits, 4)
        return self.r.choice((f"010-{a}-{b}", f"010{a}{b}", f"010 {a} {b}", f"+82 10-{a}-{b}", f"02-{a[:3]}-{b}"))

    def email(self) -> str:
        domain = self.r.choice(("gmail.com", "naver.com", "kakao.com", "daum.net", "corp-mail.co.kr"))
        return f"{self.en.user_name()}@{domain}"

    def rrn(self) -> str:
        yy, mm, dd = self.r.randint(50, 99), self.r.randint(1, 12), self.r.randint(1, 28)
        front = f"{yy:02d}{mm:02d}{dd:02d}"
        back = str(self.r.randint(1, 2)) + self._s(string.digits, 5)
        weights = (2, 3, 4, 5, 6, 7, 8, 9, 2, 3, 4, 5)
        check = (11 - sum(int(c) * w for c, w in zip(front + back, weights)) % 11) % 10
        if self.r.random() < 0.3:  # 2020-10 이후 발급분처럼 체크섬이 안 맞는 경우
            check = (check + self.r.randint(1, 9)) % 10
        return f"{front}-{back}{check}"

    def card(self) -> str:
        body = self.r.choice(("4", "5", "9")) + self._s(string.digits, 14)
        total = 0
        for i, c in enumerate(reversed(body)):
            n = int(c)
            if i % 2 == 0:
                n = n * 2 - 9 if n > 4 else n * 2
            total += n
        d = body + str((10 - total % 10) % 10)
        sep = self.r.choice(("-", " ", "-"))
        return sep.join(d[i:i + 4] for i in range(0, 16, 4))

    def account(self) -> str:
        return self.r.choice((
            f"{self._s(string.digits, 3)}-{self._s(string.digits, 2)}-{self._s(string.digits, 6)}",
            f"{self._s(string.digits, 6)}-{self._s(string.digits, 2)}-{self._s(string.digits, 6)}",
            f"{self._s(string.digits, 4)}-{self._s(string.digits, 3)}-{self._s(string.digits, 6)}"))

    def bank(self) -> str:
        return self.r.choice(("국민은행", "신한은행", "우리은행", "하나은행", "농협", "카카오뱅크", "토스뱅크", "기업은행"))

    def employee_id(self) -> str:
        return self.r.choice((f"EMP-{self.r.randint(2010, 2026)}-{self._s(string.digits, 4)}",
                              f"KR{self._s(string.digits, 7)}", f"S{self._s(string.digits, 6)}"))

    # ---- 보조 클래스 (마스킹 안 함) ----
    def placeholder(self) -> str:
        return self.r.choice(("your-api-key-here", "<YOUR_TOKEN>", "changeme", "password", "xxxxxxxxxxxxxxxx",
                              "${DB_PASSWORD}", "{{ secrets.API_KEY }}", "YOUR_SECRET_KEY", "test1234", "********",
                              "INSERT_KEY_HERE", "example-token", "user@example.com", "010-1234-5678", "<비밀번호>"))

    def hash_or_id(self) -> str:
        return self.r.choice((self._s(HEX, 40), self._s(HEX, 7), str(uuid.UUID(int=self.r.getrandbits(128), version=4)),
                              self._s(HEX, 32), "sha256:" + self._s(HEX, 64), self._s(HEX, 64)))
