from datetime import timedelta
from decimal import Decimal

from app.api.schemas.infusions import InfusionRecord
from app.services.observation_service import retrieve_latest_observation, retrieve_historical_observations
from app.observations.value_interpreter import prepare_decoded_observation
from tests.test_admission_service import db_test, event_payload, configure_identity
from tests.test_observation_retrieval_repository import (
    create_test_admission, seed_observation_group, SENDER_APPLICATION, SENDER_FACILITY,
)


def test_infusion_category_and_pagination(event_payload):
    async def scenario(connection):
        event, admission = await create_test_admission(connection, event_payload)
        admitted = event.data.admission.admitted_at
        scope = dict(source_system=event.source_system, facility_code=event.facility_code,
                     visit_number=event.data.admission.visit_number,
                     sender_application=SENDER_APPLICATION, sender_facility=SENDER_FACILITY)

        async def pump(minutes, raw, message_type='ORU^R42^ORU_R01'):
            seeded = await seed_observation_group(connection, event, admission,
                observed_at=admitted + timedelta(minutes=minutes), value=Decimal(raw), result_status='R',
                message_type=message_type, service_identifier='100000', service_text='PUMP EVENT',
                service_coding_system='99MNDRY')
            decoded = prepare_decoded_observation(dict(value_type='NM',value=raw,status='R'))
            await connection.execute('''UPDATE observations SET observation_code='157784',
                observation_text='MDC_FLOW_FLUID_PUMP', coding_system='MDC', sub_id='4.3.1.157784',
                containment_system_id='4', containment_virtual_device_id='3', containment_channel_id='1',
                containment_metric_id='157784', containment_extension_id=NULL,
                units_code='265266', units_text='MDC_DIM_MILLI_L_PER_HR', units_coding_system='MDC',
                value_type='NM', value_raw=$2, value_numeric=$3, value_decode_status=$4,
                value_decode_reason=$5, value_decoded=$6::jsonb
                WHERE observation_id=$1''', seeded['observation_id'], raw, Decimal(raw),
                decoded['value_decode_status'], decoded['value_decode_reason'], decoded['value_decoded'])
            return seeded

        first = await pump(10,'3')
        second = await pump(20,'0')
        await pump(25,'99',message_type='ORU^R01^ORU_R01')
        basic = await seed_observation_group(connection,event,admission,observed_at=admitted+timedelta(minutes=30))
        latest = await retrieve_latest_observation(connection, **scope, category='infusions')
        assert latest['observation_group_id'] == str(second['group_id'])
        assert InfusionRecord.model_validate(latest).groups[0].values['infusion_rate'] == Decimal('0')
        latest_basic = await retrieve_latest_observation(connection, **scope)
        assert latest_basic['observation_group_id'] == str(basic['group_id'])
        params = dict(start_date=admitted.date(),end_date=admitted.date(),limit=1,category='infusions')
        page1 = await retrieve_historical_observations(connection, **scope, **params)
        page2 = await retrieve_historical_observations(connection, **scope, **params,offset=1)
        assert page1['records'][0]['observation_group_id'] == str(first['group_id'])
        assert page1['pagination']['has_more'] is True
        assert page2['records'][0]['observation_group_id'] == str(second['group_id'])
        assert page2['pagination']['has_more'] is False
    db_test(scenario)
