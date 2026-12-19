"""Send ONE test push through PolicyHttpClient. Content is generic; nothing personal."""

import sys

from jobbsorterer.config import Settings
from jobbsorterer.domain.models import HealthAlert
from jobbsorterer.http.policy_client import PolicyHttpClient, build_user_agent
from jobbsorterer.notify.ntfy import NtfyNotifier


def main() -> int:
    s = Settings()
    if s.ntfy_topic is None:
        print("JOBBSORTERER_NTFY_TOPIC is not set in .env")
        return 1
    client = PolicyHttpClient(build_user_agent(s.contact))
    try:
        NtfyNotifier(client, s.ntfy_topic, s.ntfy_server, s.ntfy_min_score).alert(
            HealthAlert(problems=["Test push from Jobbsorterer (step 8). Nothing is wrong."])
        )
    except OSError as e:
        print(f"push FAILED: {e}")
        return 1
    finally:
        client.close()
    print("push sent")
    return 0


if __name__ == "__main__":
    sys.exit(main())
