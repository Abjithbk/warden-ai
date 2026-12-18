import sys

from sqlalchemy.orm import sessionmaker

from db import make_engine
from models import Execution
from repository import get_events


def main() -> None:
    with sessionmaker(make_engine())() as session:
        execution = session.get(Execution, sys.argv[1])
        print(f"status: {execution.status}   claimed_by: {execution.claimed_by}")
        for event in get_events(session, execution.id):
            print(f"{event.at:%H:%M:%S}  {event.state:<16} {event.message}")


if __name__ == "__main__":
    main()