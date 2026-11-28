import os,time,math,json,random
from datetime import datetime,timezone
import paho.mqtt.client as mqtt
client=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
client.connect_async(os.environ.get("MQTT_HOST","localhost"),1883)
client.loop_start()
while True:
    now=datetime.now(timezone.utc)
    for site,base in [("demo-outdoor",9),("demo-indoor",19)]:
        device="sim-01"
        phase=time.time()/120
        readings=[]
        def add(sensor,metric,value,unit,depth=-1):
            readings.append(dict(sensor_id=sensor,metric=metric,value=round(value,2),unit=unit,depth_cm=depth))
        add("air","air_temperature",base+3*math.sin(phase),"degC")
        add("air","relative_humidity",65-10*math.sin(phase),"percent")
        add("light","illuminance",max(0,20000*math.sin(phase)),"lux")
        add("air","pressure",1013+math.sin(phase),"hPa")
        for depth in [5,10,20,40,60]:
            add("soil-"+str(depth),"soil_temperature",base+3*math.exp(-depth/20)*math.sin(phase-depth/30),"degC",depth)
            add("soil-"+str(depth),"soil_moisture",30+depth/8+random.random(),"percent",depth)
        if client.is_connected():
            client.publish(f"agro/v1/{site}/{device}/telemetry",json.dumps(dict(schema_version=1,device_id=device,timestamp=now.isoformat(),measurements=readings)),qos=1)
    time.sleep(10)
