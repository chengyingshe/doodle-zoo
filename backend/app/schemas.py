from pydantic import BaseModel


class VisitIn(BaseModel):
    visitor_id: str
    path: str


class BirthRetryIn(BaseModel):
    deviceId: str | None = None
    guestSessionId: str | None = None


class GuestSessionIn(BaseModel):
    guestSessionId: str


class AdoptGuestIn(GuestSessionIn):
    deviceId: str | None = None


class EventIn(BaseModel):
    animalId:int
    action:str
    deviceId:str|None=None
    foodId:str|None=None
    targetId:int|None=None
    nickname:str|None=None
