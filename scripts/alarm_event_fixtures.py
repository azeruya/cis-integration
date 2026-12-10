"""Synthetic R40 fixtures based on manual v35.0 §4.4 and §6.4."""
from scripts.pump_event_fixtures import segment, SENDER, EQUIPMENT


def build_alarm_event(*, mrn, visit, bed, observed_at, control_id, phase='start',
                      parent=None, inactivation='audio-paused~alert-acknowledged',
                      anonymous=False, supporting=False):
    for value, prefix in ((mrn,'FIXTURE-MRN-'),(visit,'FIXTURE-REG-'),
                          (bed,'FIXTURE-BED-'),(control_id,'FIXTURE-ORU-')):
        if not value.startswith(prefix) or not all(c.isascii() and (c.isalnum() or c in '_-') for c in value):
            raise ValueError('Synthetic identifiers required')
    if observed_at.utcoffset() is None or phase not in ('start','end'):
        raise ValueError('Invalid fixture time or phase')
    stamp=observed_at.strftime('%Y%m%d%H%M%S%z')
    rows=['|'.join(['MSH','^~\\&',SENDER,'MINDRAY','CIS','HOSPITAL01',stamp,'','ORU^R40^ORU_R40',control_id,'T','2.6','','','AL','NE'])]
    if not anonymous:
        rows += [segment('PID',{1:1,3:mrn+'^^^HOSPITAL01^PI',5:'Synthetic^Fixture',7:'20000520',8:'M'}),
                 segment('PV1',{1:1,2:'I',3:'ICU^FIXTURE-ROOM^'+bed+'^HOSPITAL01',19:visit})]
    obr={1:1,3:control_id+'^'+SENDER,4:'196616^MDC_EVT_ALARM^MDC',7:stamp}
    if parent is not None:
        if not str(parent).isascii() or not str(parent).isdigit():
            raise ValueError('Synthetic numeric parent required')
        obr[29]='^'+str(parent)+'&'+SENDER.replace('^','&')
    rows.append(segment('OBR',obr))
    path='1.3.1.150456'
    def facet(n,code,text,typ,value,**extra):
        fields={1:n,2:typ,3:code+'^'+text+'^MDC',4:path+'.'+str(n),5:value,11:'R'}
        fields.update({int(k[1:]):v for k,v in extra.items()})
        rows.append(segment('OBX',fields))
    equip=EQUIPMENT+'^^'+EQUIPMENT+'^EUI-64'
    facet(1,'196616','MDC_EVT_ALARM','CWE','196674^MDC_EVT_LO_VAL_LT_LIM^MDC',f8=('L' if phase=='start' else 'N')+'~PH~SP',f14=stamp,f18=equip)
    facet(2,'150456','MDC_PULS_OXIM_SAT_O2','NM','88',f6='262688^MDC_DIM_PERCENT^MDC',f7='90-100',f14=stamp)
    facet(3,'68481','MDC_ATTR_EVENT_PHASE','ST',phase)
    facet(4,'68482','MDC_ATTR_ALARM_STATE','ST','active' if phase=='start' else 'latched')
    if inactivation is not None:
        facet(5,'68483','MDC_ATTR_ALARM_INACTIVATION_STATE','ST',inactivation)
    facet(6,'68484','MDC_ATTR_ALARM_PRIORITY','ST','PH')
    facet(7,'68485','MDC_ATTR_ALERT_TYPE','ST','SP')
    if supporting:
        rows.append(segment('OBR',{1:2,4:'182777000^monitoring of patient^SCT',7:stamp}))
        rows.append(segment('OBX',{1:1,2:'NM',3:'150456^MDC_PULS_OXIM_SAT_O2^MDC',4:path,5:'88',6:'262688^MDC_DIM_PERCENT^MDC',11:'R',14:stamp,18:equip}))
    return '\r'.join(rows)+'\r'
