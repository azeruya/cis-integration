from datetime import timedelta
from tests.test_admission_service import db_test, event_payload, configure_identity
from tests.test_observation_retrieval_repository import (
    create_test_admission, seed_observation_group, retrieve_latest,
    SENDER_APPLICATION, SENDER_FACILITY,
)
from app.repositories.observation_repository import find_historical_observation_groups


def test_waveform_selection_and_alarm_association(event_payload):
    async def scenario(connection):
        event, admission = await create_test_admission(connection, event_payload)
        admitted = event.data.admission.admitted_at

        async def seed(minutes, **kwargs):
            rec = await seed_observation_group(connection,event,admission,
                observed_at=admitted+timedelta(minutes=minutes),
                service_identifier='BOUNDED WAVEFORM', service_coding_system='',
                observation_code='150032',strict_metadata=False,**kwargs)
            await connection.execute('''UPDATE observation_groups SET group_observation_end_at=group_observed_at+interval '6 seconds'
                WHERE observation_group_id=$1''',rec['group_id'])
            await connection.execute('''UPDATE observations SET observed_at=NULL, value_type='NA', value_raw='800^850',
                sub_id='1.1.1.150032', containment_metric_id='150032', containment_extension_id=NULL,
                raw_obx_segment='OBX|1|NA|150032^MDC_PRESS_BLD_ART^MDC|1.1.1.150032|800^850||||||R'
                WHERE observation_id=$1''',rec['observation_id'])
            return rec

        first = await seed(10,message_type='ORU^R40^ORU_R40')
        second = await seed(20,message_type='ORU^R40^ORU_R40')
        await seed(30,message_type='ORU^R01^ORU_R01')
        await seed(35,message_type='ORU^R40^ORU_R40',sender_facility='OTHER')
        # Insert a matched sibling alarm in the exact same message.
        sibling = await connection.fetchval('''INSERT INTO observation_groups
            (integration_message_id,group_index,group_observed_at,resolved_patient_id,resolved_admission_id,
             match_status,match_method,observation_code,observation_text,coding_system)
            SELECT integration_message_id,2,group_observation_end_at,resolved_patient_id,resolved_admission_id,
             'matched','patient_and_encounter','196616','MDC_EVT_ALARM','MDC'
            FROM observation_groups WHERE observation_group_id=$1 RETURNING observation_group_id''',second['group_id'])
        await connection.execute('''INSERT INTO observations
            (observation_group_id,observation_code,coding_system,value_type,value_raw,sub_id,containment_extension_id,
             result_status,abnormal_flags,observed_at,raw_obx_segment)
            SELECT observation_group_id,'196616','MDC','CWE','196674^MDC_EVT_LO_VAL_LT_LIM^MDC','1.1.1.150037.1','1',
             'R','L~PH~SP',group_observed_at,'SYNTHETIC' FROM observation_groups WHERE observation_group_id=$1''',sibling)
        latest = await retrieve_latest(connection,event,category='waveforms')
        assert latest['observation_group_id'] == second['group_id']
        assert latest['associated_alarm_group_id'] == str(sibling)
        assert latest['alarm_context_valid'] is True
        await connection.execute("UPDATE observations SET abnormal_flags='L~PH~SP~DEMO' WHERE observation_group_id=$1",sibling)
        assert (await retrieve_latest(connection,event,category='waveforms'))['alarm_context_valid'] is False
        scope = dict(source_system=event.source_system,facility_code=event.facility_code,
            visit_number=event.data.admission.visit_number,sender_application=SENDER_APPLICATION,
            sender_facility=SENDER_FACILITY,start_at=admitted,end_at_exclusive=admitted+timedelta(days=1),
            category='waveforms',limit=1)
        assert (await find_historical_observation_groups(connection,**scope))[0]['observation_group_id'] == first['group_id']
        assert (await find_historical_observation_groups(connection,**scope,offset=1))[0]['observation_group_id'] == second['group_id']
        await connection.execute("UPDATE observation_groups SET group_observation_end_at=NULL WHERE observation_group_id=$1",second['group_id'])
        assert (await retrieve_latest(connection,event,category='waveforms'))['observation_group_id'] == first['group_id']
    db_test(scenario)
