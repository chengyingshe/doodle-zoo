"""Domain-neutral economy mechanisms; DomainPacks provide content and tuning."""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Protocol
import hashlib

@dataclass(frozen=True)
class Recipe:
    key: str; inputs: dict[str,int]; output: str; duration_minutes: int
    cost: dict[str,float] = field(default_factory=dict); tier: int = 1

@dataclass
class ProductionJob:
    craft_id: str; agent_id: str; recipe: str; started_at: float
    progress: float = 0.0; state: str = "crafting"; station: int|None = None
    reserved: dict[str,int] = field(default_factory=dict)

@dataclass(frozen=True)
class TradeOrder:
    order_id: str; seller_id: str; item: str; quantity: int; price: int; currency: str

class EconomyPlugin(Protocol):
    def target_recipe(self, agent): ...
    async def try_start(self, agent, ctx): ...
    async def complete(self, agent, ctx): ...
    async def release(self, agent, ctx): ...
    async def quote(self, request, ctx): ...
    async def trade(self, quote, ctx): ...
    async def ledger(self, entry, ctx): ...

class NullEconomy:
    def target_recipe(self, agent): return None
    async def try_start(self, agent, ctx): return None
    async def complete(self, agent, ctx): return []
    async def release(self, agent, ctx): return None
    async def quote(self, request, ctx): return None
    async def trade(self, quote, ctx): return None
    async def ledger(self, entry, ctx): return None

class EconomyError(ValueError): pass

class EconomyEngine:
    """Deterministic reference mechanism: inventory, production, and trading."""
    def __init__(self, config: dict[str,Any]):
        self.config=config
        self.recipes={k: Recipe(k,dict(v['inputs']),v.get('output',k),int(v['minutes']),dict(v.get('cost',{})),int(v.get('tier',1))) for k,v in config.get('recipes',{}).items()}
        cap=config.get('capacity',{}); self.capacity=int(cap.get('bag',30)); self.item_capacity=int(cap.get('perItem',12))
        workshop=config.get('workshop',{}); self.stations=int(workshop.get('stations',3)); self.queue_capacity=int(workshop.get('queueCapacity',2))
        self.jobs={}; self.orders={}; self.balances={}; self.daily_volume={}; self.amm_reserves={}
    def validate(self):
        if self.capacity<=0 or self.item_capacity<=0 or self.stations<=0 or self.queue_capacity<0: raise EconomyError('capacity and station limits must be valid')
        for key,r in self.recipes.items():
            if not key or not r.inputs or any(int(q)<=0 for q in r.inputs.values()) or r.duration_minutes<=0 or r.tier<1: raise EconomyError(f'invalid recipe: {key}')
            if r.output not in self.config.get('items',{}) and self.config.get('items'): raise EconomyError(f'unknown output: {r.output}')
        return True
    @staticmethod
    def used_slots(bag): return sum(max(0,int(q)) for q in bag.values())
    def can_add(self,bag,item,quantity=1): return quantity>=0 and self.used_slots(bag)+quantity<=self.capacity and bag.get(item,0)+quantity<=self.item_capacity
    def reserve(self,bag,recipe):
        if recipe not in self.recipes: raise EconomyError(f'unknown recipe: {recipe}')
        inputs=self.recipes[recipe].inputs
        if any(bag.get(k,0)<q for k,q in inputs.items()): raise EconomyError('insufficient inputs')
        for k,q in inputs.items():
            bag[k]-=q
            if not bag[k]: del bag[k]
        return dict(inputs)
    def snapshot(self,bag,version=0): return {'version':int(version),'items':dict(sorted((k,int(v)) for k,v in bag.items() if v))}
    def reconcile(self,local,stored):
        lv,sv=int(local.get('version',0)),int(stored.get('version',0))
        if sv>lv: return {'version':sv,'items':dict(stored.get('items',{}))}
        if sv==lv and dict(local.get('items',{}))!=dict(stored.get('items',{})): raise EconomyError('equal-version inventory mismatch')
        return {'version':lv,'items':dict(local.get('items',{}))}
    def station_assignment(self,arrivals,occupied):
        result=dict(occupied); used=set(result.values()); free=[s for s in range(self.stations) if s not in used]
        waiting=sorted((float(t),str(a)) for t,a in arrivals if str(a) not in result)
        for (_,aid),station in zip(waiting,free): result[aid]=station
        return result,[aid for _,aid in waiting[len(free):len(free)+self.queue_capacity]]
    def efficiency(self,state,level=1):
        cfg=self.config.get('efficiency',{'minimum':.6,'maximum':1.,'weights':{'satiety':.4,'energy':.4,'mood':.2},'levelStep':.03,'levelCap':1.3})
        weighted=sum(float(state.get(k,75))/100*w for k,w in cfg['weights'].items())
        return max(cfg['minimum'],min(cfg['maximum'],weighted))*min(cfg.get('levelCap',1.3),1+cfg.get('levelStep',.03)*max(0,int(level)-1))
    def complete_once(self,job,bag,collection=None):
        if job.state=='done': return False
        r=self.recipes[job.recipe]; target=collection if r.tier>=3 else bag
        if r.tier<3 and not self.can_add(target,r.output): return False
        target[r.output]=target.get(r.output,0)+1; job.state='done'; return True
    def pity_roll(self,misses,draw):
        hit=float(draw)<float(self.config.get('byproductChance',.03)) or misses>=15
        return hit,0 if hit else misses+1
    def seed_balance(self, account, amount, currency='coins'):
        """Public setup operation for a game's initial account balances."""
        if isinstance(amount, bool) or not isinstance(amount, (int, float)) or amount < 0:
            raise EconomyError('invalid initial balance')
        if currency not in {'coins', 'acorns'}: raise EconomyError('invalid currency')
        self.balances[(str(account), currency)] = amount

    def balance(self, account, currency='coins'):
        """Read an account balance without reaching into the ledger."""
        if currency not in {'coins', 'acorns'}: raise EconomyError('invalid currency')
        return self.balances.get((str(account), currency), 0)

    def balances_for(self, currency='coins'):
        """Return public account balances for a currency."""
        if currency not in {'coins', 'acorns'}: raise EconomyError('invalid currency')
        return {account: value for (account, unit), value in self.balances.items() if unit == currency}

    def create_order(self,seller_id,item,quantity,price,currency='coins'):
        if quantity<=0 or price<0 or currency not in {'coins','acorns'}: raise EconomyError('invalid order')
        oid=hashlib.sha256(f'{seller_id}:{item}:{quantity}:{price}:{currency}:{len(self.orders)}'.encode()).hexdigest()[:24]
        self.orders[oid]=TradeOrder(oid,str(seller_id),item,int(quantity),int(price),currency); return self.orders[oid]
    def fill_order(self,order_id,buyer_id,*,day=None,max_balance=10000,daily_limit=10000):
        order=self.orders.get(order_id)
        if not order: raise EconomyError('unknown or already filled order')
        if str(buyer_id)==order.seller_id: raise EconomyError('self trade')
        key=(str(buyer_id),order.currency); seller=(order.seller_id,order.currency); daykey=(str(buyer_id),day or '')
        if self.balances.get(key,0)<order.price: raise EconomyError('insufficient balance')
        if self.balances.get(seller,0)+order.price>max_balance: raise EconomyError('balance cap exceeded')
        if self.daily_volume.get(daykey,0)+order.price>daily_limit: raise EconomyError('daily limit exceeded')
        self.balances[key]-=order.price; self.balances[seller]=self.balances.get(seller,0)+order.price; self.daily_volume[daykey]=self.daily_volume.get(daykey,0)+order.price
        del self.orders[order_id]; return order
    def amm_quote(self,item,quantity,currency='coins'):
        if quantity<=0 or currency not in {'coins','acorns'}: raise EconomyError('invalid AMM request')
        reserve,price=self.amm_reserves.get((item,currency),(1000,1)); return max(1,int(price*quantity*(1+quantity/max(1,reserve))))
    def visitor_purchase(self,item,quantity,*,currency='coins',balance=0,max_balance=10000):
        quote=self.amm_quote(item,quantity,currency)
        if quote>balance or quote>max_balance: raise EconomyError('visitor balance cap exceeded')
        return {'item':item,'quantity':quantity,'currency':currency,'price':quote}
