from .Sunsynk import Sunsynk


# Deye hybrid inverters share hardware and register maps with Sunsynk
# (and Sol-Ark). This alias lets users configure "device: type: Deye" with a
# "deye:" settings block; all options are identical to the Sunsynk device.
class Deye(Sunsynk):
    NAME = 'Deye'
    CONFIG_KEY = 'deye'
