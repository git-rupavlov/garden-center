"""Garden journal, independent of sensor availability."""
from uuid import UUID, uuid4
from datetime import date
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from inventory import connect, check_zone
router=APIRouter(prefix="/api/journal",tags=["Journal"])
def initialize(c):
    c.execute("""CREATE TABLE IF NOT EXISTS crop_cycles(
      id uuid PRIMARY KEY, site text NOT NULL REFERENCES sites(id),
      crop text NOT NULL, variety text NOT NULL, season int NOT NULL,
      zone_id uuid, UNIQUE(site,id),
      FOREIGN KEY(site,zone_id) REFERENCES zones(site,id));
      CREATE TABLE IF NOT EXISTS journal_events(
      id uuid PRIMARY KEY, site text NOT NULL, cycle_id uuid NOT NULL,
      event_date date NOT NULL, kind text NOT NULL, note text NOT NULL,
      FOREIGN KEY(site,cycle_id) REFERENCES crop_cycles(site,id));
      CREATE INDEX IF NOT EXISTS journal_site_date ON journal_events(site,event_date);""")
class Cycle(BaseModel):
    crop:str=Field(min_length=1,max_length=120)
    variety:str=Field(default="",max_length=120)
    season:int=Field(ge=1900,le=2200)
    zone_id:UUID|None=None
class Event(BaseModel):
    cycle_id:UUID
    event_date:date
    kind:Literal["sowing","germination","seedling","transplant","vegetative","flowering","fruiting","harvest","watering","fertilizing","problem","observation","end"]
    note:str=Field(default="",max_length=4000)
def require_site(c,site):
    if not c.execute("SELECT 1 FROM sites WHERE id=%s",(site,)).fetchone():
        raise HTTPException(404,"Unknown site")
@router.get("/{site}/cycles")
def cycles(site:str):
    with connect() as c:
        require_site(c,site)
        return c.execute("SELECT * FROM crop_cycles WHERE site=%s ORDER BY season DESC,crop,variety,id",(site,)).fetchall()
@router.post("/{site}/cycles",status_code=201)
def add_cycle(site:str,p:Cycle):
    with connect() as c:
        require_site(c,site)
        check_zone(c,site,p.zone_id)
        return c.execute("INSERT INTO crop_cycles VALUES(%s,%s,%s,%s,%s,%s) RETURNING *",(uuid4(),site,p.crop,p.variety,p.season,p.zone_id)).fetchone()
@router.get("/{site}/events")
def events(site:str,start:date|None=None,end:date|None=None):
    if start and end and start>end:raise HTTPException(422,"Invalid date range")
    with connect() as c:
        require_site(c,site)
        return c.execute("""SELECT e.*,c.crop,c.variety,c.season FROM journal_events e
          JOIN crop_cycles c ON c.site=e.site AND c.id=e.cycle_id
          WHERE e.site=%s AND (%s::date IS NULL OR e.event_date >= %s)
          AND (%s::date IS NULL OR e.event_date <= %s)
          ORDER BY e.event_date,e.id""",(site,start,start,end,end)).fetchall()
@router.post("/{site}/events",status_code=201)
def add_event(site:str,p:Event):
    with connect() as c:
        require_site(c,site)
        if not c.execute("SELECT 1 FROM crop_cycles WHERE site=%s AND id=%s",(site,p.cycle_id)).fetchone():
            raise HTTPException(422,"Cycle does not belong to site")
        return c.execute("INSERT INTO journal_events VALUES(%s,%s,%s,%s,%s,%s) RETURNING *",(uuid4(),site,p.cycle_id,p.event_date,p.kind,p.note)).fetchone()
@router.put("/{site}/events/{event_id}")
def update_event(site:str,event_id:UUID,p:Event):
    with connect() as c:
        if not c.execute("SELECT 1 FROM crop_cycles WHERE site=%s AND id=%s",(site,p.cycle_id)).fetchone():
            raise HTTPException(422,"Cycle does not belong to site")
        row=c.execute("UPDATE journal_events SET cycle_id=%s,event_date=%s,kind=%s,note=%s WHERE site=%s AND id=%s RETURNING *",(p.cycle_id,p.event_date,p.kind,p.note,site,event_id)).fetchone()
        if not row:raise HTTPException(404,"Event not found")
        return row
@router.delete("/{site}/events/{event_id}")
def delete_event(site:str,event_id:UUID):
    with connect() as c:
        if not c.execute("DELETE FROM journal_events WHERE site=%s AND id=%s RETURNING id",(site,event_id)).fetchone():raise HTTPException(404,"Event not found")
        return {"deleted":True}
