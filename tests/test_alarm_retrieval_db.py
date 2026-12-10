from datetime import timedelta
from tests.test_admission_service import db_test, event_payload, configure_identity
from tests.test_observation_retrieval_repository import (
    create_test_admission, seed_observation_group, retrieve_latest,
    SENDER_APPLICATION, SENDER_FACILITY,
)
from app.repositories.observation_repository import find_historical_observation_groups


def test_alarm_selection_and_metadata_time(event_payload):
    async def scenario(connection):
        event, admission = await create_test_admission(connection, event_payload)
        admitted = event.data.admission.admitted_at

        async def seed(minutes, message_type='ORU^R40^ORU_R40', **kwargs):
            return await seed_observation_group(connection, event, admission,
                observed_at=admitted+timedelta(minutes=minutes), message_type=message_type,
                service_identifier='196616', service_text='MDC_EVT_ALARM',
                service_coding_system='MDC', observation_code='196616', strict_metadata=False, **kwargs)

        first = await seed(10)
        second = await seed(20)
        await seed(25, message_type='ORU^R01^ORU_R01')
        await seed(27, sender_facility='OTHER')
        await connection.execute("""UPDATE integration_messages SET raw_message=$2
            WHERE integration_message_id=$1""", second['message_id'], 'MSH|^~\\&|SYNTHETIC')
        await connection.execute("""UPDATE observation_groups SET obr_parent_raw='^123&Gateway'
            WHERE observation_group_id=$1""", second['group_id'])
        await connection.execute("""INSERT INTO observations
            (observation_group_id, observation_code, observation_text, coding_system,
             sub_id, containment_extension_id, value_type, value_raw, result_status, raw_obx_segment)
            VALUES ($1,'68481','MDC_ATTR_EVENT_PHASE','MDC','1.3.1.150456.3','3','ST','start','R',
            'OBX|3|ST|68481^MDC_ATTR_EVENT_PHASE^MDC|1.3.1.150456.3|start||||||R')""", second['group_id'])
        latest = await retrieve_latest(connection,event,category='alarms')
        assert latest['observation_group_id'] == second['group_id']
        assert latest['msh_prefix'] == 'MSH|^~\\&|'
        assert latest['obr_parent_raw'] == '^123&Gateway'
        assert len(latest['observations']) == 2
        scope = dict(source_system=event.source_system,facility_code=event.facility_code,
            visit_number=event.data.admission.visit_number,sender_application=SENDER_APPLICATION,
            sender_facility=SENDER_FACILITY,start_at=admitted,end_at_exclusive=admitted+timedelta(days=1),
            category='alarms',limit=1)
        page1 = await find_historical_observation_groups(connection,**scope)
        page2 = await find_historical_observation_groups(connection,**scope,offset=1)
        assert page1[0]['observation_group_id'] == first['group_id']
        assert page2[0]['observation_group_id'] == second['group_id']
        await connection.execute("UPDATE observations SET observed_at=NULL WHERE observation_id=$1", second['observation_id'])
        assert (await retrieve_latest(connection,event,category='alarms'))['observation_group_id'] == first['group_id']
    db_test(scenario)
