"""Reduced synthetic R42 fixtures based on Mindray v35.0 §6.10.1."""
from datetime import datetime

SENDER = 'MINDRAY_EGATEWAY^00A0370027E84537^EUI-64'
EQUIPMENT = 'F2196B04B109C902'
DIM = '262656^MDC_DIM_DIMLESS^MDC'
ML = '263762^MDC_DIM_MILLI_L^MDC'
RATE = '265266^MDC_DIM_MILLI_L_PER_HR^MDC'


def segment(name, fields):
    return '|'.join([name] + [str(fields.get(i, '')) for i in range(1, max(fields)+1)])


def build_pump_event(profile, *, mrn, visit, bed, observed_at, control_id):
    for value, prefix in ((mrn, 'FIXTURE-MRN-'), (visit, 'FIXTURE-REG-'),
                          (bed, 'FIXTURE-BED-'), (control_id, 'FIXTURE-ORU-')):
        if not value.startswith(prefix) or not all(c.isascii() and (c.isalnum() or c in '_-') for c in value):
            raise ValueError('Synthetic identifiers required')
    if not isinstance(observed_at, datetime) or observed_at.utcoffset() is None:
        raise ValueError('Timezone-aware observation time required')
    stamp = observed_at.strftime('%Y%m%d%H%M%S%z')
    segments = [
        '|'.join(['MSH', '^~\\&', SENDER, 'MINDRAY', 'CIS', 'HOSPITAL01', stamp, '', 'ORU^R42^ORU_R01', control_id, 'T', '2.6', '', '', 'AL', 'NE']),
        segment('PID', {1: 1, 3: mrn+'^^^HOSPITAL01^PI', 5: 'Synthetic^Fixture', 7: '20000520', 8: 'M'}),
        segment('PV1', {1: 1, 2: 'I', 3: 'ICU^FIXTURE-ROOM^'+bed+'^HOSPITAL01', 19: visit}),
        segment('OBR', {1: 1, 4: '100000^PUMP EVENT^99MNDRY', 7: stamp}),
    ]
    equipment = f'{EQUIPMENT}^Pump^{EQUIPMENT}^EUI-64'
    def obx(code, text, path, typ, value='', unit='', system='MDC', status='R', explicit=False, flag=''):
        fields = {1: len(segments)-3, 2: typ, 3: f'{code}^{text}^{system}', 4: path, 5: value, 6: unit, 8: flag, 11: status}
        if typ or flag:
            fields[14] = stamp
        if explicit:
            fields[18] = equipment
        segments.append(segment('OBX', fields))
    def root(code, text, path, explicit=False):
        obx(code, text, path, '', status='X', explicit=explicit)
    if profile == 'legacy':
        obx('188736', 'MDC_MASS_BODY_ACTUAL', '1.10.1.188736', 'NM', '69', '263875^MDC_DIM_KILO_G^MDC', explicit=True)
        path = '1.37.1'
        obx('988', 'MNDRY_SLOT_NUM', path+'.988', 'ST', '1', DIM, system='99MNDRY')
        drug_code = '184514'
    elif profile == 'dedicated':
        root('69965', 'MDC_DEV_MON_PHYSIO_MULTI_PARAM_MDS', '1.0.0.0', True)
        obx('188736', 'MDC_MASS_BODY_ACTUAL', '1.10.1.188736', 'NM', '69', '263875^MDC_DIM_KILO_G^MDC')
        root('70049', 'MDC_DEV_PUMP_INFUS_LVP_MDS', '4.0.0.0', True)
        root('70067', 'MDC_DEV_PUMP_DELIVERY_INFO', '4.0.1.0')
        obx('184519', 'MDC_PUMP_INFUSING_STATUS', '4.0.1.184519', 'CNE', '477284^MDC_ENUMGV_PUMP_INFUSING_STATUS__pump-status-infusing^MDC', DIM)
        root('70050', 'MDC_DEV_PUMP_INFUS_LVP_VMD', '4.3.0.0')
        root('70071', 'MDC_DEV_PUMP_INFUSATE_SOURCE_PRIMARY_CHAN', '4.3.1.0')
        path = '4.3.1'
        drug_code = '184468'
    else:
        raise ValueError('Unknown fixture profile')
    obx(drug_code, 'MDC_DRUG_NAME_LABEL', path+'.'+drug_code, 'ST', 'Synthetic Drug', DIM)
    obx('157784', 'MDC_FLOW_FLUID_PUMP', path+'.157784', 'NM', '58.00', RATE)
    obx('157993', 'MDC_VOL_FLUID_DELIV_TOTAL', path+'.157993', 'NM', '1.25', ML)
    obx('184508', 'MDC_PUMP_STAT', path+'.184508', 'CNE', '60067^MNDRY_INFUSION_STATUS_RUNNING^99MNDRY', DIM)
    obx('747', 'MNDRY_DEVICE_ID', path+'.747', 'ST', 'SYNTHETIC-PUMP-001', DIM, system='99MNDRY')
    if profile == 'dedicated':
        root('70079', 'MDC_DEV_PUMP_CLINICIAN_DOSE_INFO', '4.3.5.0')
        obx('157993', 'MDC_VOL_FLUID_DELIV_TOTAL', '4.3.5.157993', 'NM', '0.05', ML)
        obx('158008', 'MDC_DEV_PUMP_PROGRAM_DELIVERY_MODE', '4.3.5.158008', 'CNE', '477312^MDC_ENUMGV_PUMP_PROGRAM_DELIVERY_MODE__pump-program-delivery-mode-continuous^MDC', DIM)
        obx('157916', 'MDC_TIME_PD_REMAIN', '4.3.5.157916', '', unit='264352^MDC_DIM_MIN^MDC', status='X', flag='INV')
    return '\r'.join(segments)+'\r'
