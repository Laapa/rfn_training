"""Минимальный IOC только для tests/test_epics.py (в программу и exe не входит). Нужен caproto.
PV как у EpicsResonator по шаблону: RF2:MOD:Ucav, RF2:CAV:Vac ... для RF2, RF3, RF4. Никакой «физики»:
U = уставка, вакуум 1e-9; кнопки меняют «Готовность»; RF<n>:CAV:GaugeOff=1 - вакуум 0 с пометкой INVALID.
Слушает только 127.0.0.1 (порт задаёт тест через EPICS_CAS_SERVER_PORT)."""
from caproto import AlarmSeverity, AlarmStatus
from caproto.server import PVGroup, pvproperty, run


class Resonator(PVGroup):
    ModSt = pvproperty(value=1, name="MOD:ModSt", read_only=True)
    ModU = pvproperty(value=1, name="MOD:ModU", read_only=True)
    ModI = pvproperty(value=0, name="MOD:ModI", read_only=True)
    RfOn = pvproperty(value=1, name="MOD:RfOn", read_only=True)
    Fault = pvproperty(value=0, name="MOD:Fault", read_only=True)
    Ucav = pvproperty(value=0.0, name="MOD:Ucav", read_only=True)
    Ifid = pvproperty(value=0.0, name="MOD:Ifid", read_only=True)
    UcavSetpoint = pvproperty(value=0.0, name="MOD:UcavSetpoint")
    IfidSetpoint = pvproperty(value=0.0, name="MOD:IfidSetpoint")
    ModOn = pvproperty(value=0, name="MOD:ModOn")
    ModOff = pvproperty(value=0, name="MOD:ModOff")
    RstAll = pvproperty(value=0, name="MOD:RstAll")
    # своя тревога у вакуума: в caproto по умолчанию тревога общая на всю группу PV
    Vac = pvproperty(value=1e-9, name="CAV:Vac", read_only=True, alarm_group="vac")
    GaugeOff = pvproperty(value=0, name="CAV:GaugeOff")
    SspaPforw = pvproperty(value=0.05, name="SSPA:SspaPforw", read_only=True)
    SspaPrefl = pvproperty(value=0.05, name="SSPA:SspaPrefl", read_only=True)

    @UcavSetpoint.putter
    async def UcavSetpoint(self, instance, value):
        await self.Ucav.write(value)
        return value

    @IfidSetpoint.putter
    async def IfidSetpoint(self, instance, value):
        await self.Ifid.write(value)
        return value

    async def _on(self, on):
        await self.ModSt.write(int(on))
        await self.RfOn.write(int(on))

    @ModOn.putter
    async def ModOn(self, instance, value):
        if value:
            await self._on(True)
        return 0

    @ModOff.putter
    async def ModOff(self, instance, value):
        if value:
            await self._on(False)
        return 0

    @RstAll.putter
    async def RstAll(self, instance, value):
        return 0

    @GaugeOff.putter
    async def GaugeOff(self, instance, value):
        # пометку тревоги caproto ставит отдельно от значения
        await self.Vac.write(0.0 if value else 1e-9)
        sev = AlarmSeverity.INVALID_ALARM if value else AlarmSeverity.NO_ALARM
        await self.Vac.alarm.write(severity=sev, status=AlarmStatus.COMM if value else AlarmStatus.NO_ALARM)
        return value


class StandLike(PVGroup):
    """Как на СКИФ (данные от коллег): у резонатора только напряжение и вакуум, имена из разных систем."""
    U14 = pvproperty(value=120.0, name="RF-MR:CAV14:LLRF-CavityVoltage:Mea", read_only=True)
    U15 = pvproperty(value=130.0, name="RF-MR:CAV15:LLRF-CavityVoltage:Mea", read_only=True)
    V12 = pvproperty(value=2e-9, name="PS-SA7:RG1:RK2:IPC1_2-I:Mea", read_only=True)
    V33 = pvproperty(value=3e-9, name="PS-SA7:RG1:RK1:IPC3_3-I:Mea", read_only=True)

    @U14.scan(period=0.5)
    async def U14(self, instance, async_lib):
        """Напряжение плавно ходит туда-обратно, вакуум хуже при большем напряжении - чтобы V(U) было что рисовать."""
        import math
        import time
        k = (math.sin(time.time() / 5) + 1) / 2
        await instance.write(100 + 50 * k)
        await self.U15.write(110 + 40 * k)
        await self.V12.write(1e-9 * (1 + 5 * k ** 2))
        await self.V33.write(2e-9 * (1 + 3 * k ** 3))


if __name__ == "__main__":
    pvdb = {}
    for p in ("RF2", "RF3", "RF4"):
        pvdb.update(Resonator(prefix=p + ":").pvdb)
    pvdb.update(StandLike(prefix="").pvdb)
    run(pvdb, interfaces=["127.0.0.1"])
