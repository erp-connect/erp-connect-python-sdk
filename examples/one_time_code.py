"""Send a one-time code to a customer and check what they type.

    CONNECT_API_KEY=cnk_... python examples/one_time_code.py <mobile>

One-time codes must be switched on for your account. Connect sends the code and checks it;
the code itself never comes back to you.
"""

import sys

from ingeniouspro_connect import Connect, RateLimitError

if len(sys.argv) < 2:
    sys.exit(__doc__)  # how to run it

mobile = sys.argv[1]

with Connect() as connect:
    try:
        sent = connect.send_otp(mobile, purpose="login", end_user_ip="203.0.113.9")
    except RateLimitError as error:
        sys.exit(f"Too soon - try again in {error.retry_after or 'a few'} seconds.")
    print(f"Code sent; it expires at {sent.expires_at:%H:%M}.")

    typed = input("Code the customer typed: ").strip()
    check = connect.verify_otp(sent.verification_id, typed)
    if check:
        print("Verified.")
    else:
        print(f"Not verified ({check.reason}); {check.attempts_left} attempts left.")
