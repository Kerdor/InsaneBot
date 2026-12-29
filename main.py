import sys

from bot.core import config, devreload
from bot.core.client import InsaneBot

if __name__ == "__main__":
    bot = InsaneBot()
    bot.run(config.TOKEN)
    if bot.restart_requested:
        sys.exit(devreload.RESTART_CODE)