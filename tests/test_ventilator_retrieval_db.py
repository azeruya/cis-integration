from datetime import timedelta
from decimal import Decimal

from app.observations.value_interpreter import prepare_decoded_observation
from app.services.observation_service import (
    retrieve_latest_observation, retrieve_historical_observations,
)
from tests.test_admission_service import db_test, event_payload, configure_identity
from tests.test_observation_retrieval_repository import (
    create_test_admission, seed_observation_group,
    SENDER_APPLICATION, SENDER_FACILITY,
)


def test_ventilator_category_mode_only_and_pagination(event_payload):
    async def scenario(connection):
        event, admission = await create_test_admission(connection, event_payload)
        admitted = event.data.admission.admitted_at
        scope = dict(source_system=event.source_system, facility_code=event.facility_code,
                     visit_number=event.data.admission.visit_number,
                     sender_application=SENDER_APPLICATION, sender_facility=SENDER_FACILITY)
        numeric = await seed_observation_group(
            connection, event, admission, observed_at=admitted + timedelta(minutes=10),
            value=Decimal('22'),
        )
        await connection.execute('''
            UPDATE observations SET observation_code='152490',
                observation_text='MDC_VENT_RESP_BTSD_PSAZC_RATE',
                sub_id='1.13.1.152490', containment_system_id='1',
                containment_virtual_device_id='13', containment_channel_id='1',
                containment_metric_id='152490', containment_extension_id=NULL,
                units_code='264928', units_text='MDC_DIM_RESP_PER_MIN', units_coding_system='MDC'
            WHERE observation_id=$1
        ''', numeric['observation_id'])
        mode = await seed_observation_group(
            connection, event, admission, observed_at=admitted + timedelta(minutes=20),
            result_status='R',
        )
        raw = '50005^MNDRY_VENT_MODE_VCV^99MNDRY'
        decoded = prepare_decoded_observation(dict(value_type='CNE', value=raw, status='R'))
        await connection.execute('''
            UPDATE observations SET observation_code='184352',
                observation_text='MDC_VENT_MODE',
                sub_id='1.13.3.184352', containment_system_id='1',
                containment_virtual_device_id='13', containment_channel_id='3',
                containment_metric_id='184352', containment_extension_id=NULL,
                units_code='262656', units_text='MDC_DIM_DIMLESS', units_coding_system='MDC',
                value_type='CNE', value_raw=$2, value_numeric=NULL,
                value_decode_status=$3, value_decode_reason=$4, value_decoded=$5::jsonb
            WHERE observation_id=$1
        ''', mode['observation_id'], raw, decoded['value_decode_status'],
            decoded['value_decode_reason'], decoded['value_decoded'])
        basic = await seed_observation_group(connection, event, admission,
                                            observed_at=admitted + timedelta(minutes=30))
        latest = await retrieve_latest_observation(connection, **scope, category='ventilator')
        assert latest['observation_group_id'] == str(mode['group_id'])
        assert latest['groups'][0]['ventilation_mode']['code'] == '50005'
        assert latest['groups'][0]['measured']['respiratory_rate_measured'] is None
        latest_basic = await retrieve_latest_observation(connection, **scope)
        assert latest_basic['observation_group_id'] == str(basic['group_id'])
        assert len(latest_basic['vital_signs']) == 8
        params = dict(start_date=admitted.date(), end_date=admitted.date(), limit=1,
                      category='ventilator')
        first = await retrieve_historical_observations(connection, **scope, **params)
        second = await retrieve_historical_observations(connection, **scope, **params, offset=1)
        assert first['records'][0]['observation_group_id'] == str(numeric['group_id'])
        assert first['records'][0]['groups'][0]['measured']['respiratory_rate_measured'] == Decimal('22')
        assert first['pagination']['has_more'] is True
        assert second['records'][0]['observation_group_id'] == str(mode['group_id'])
        assert second['pagination']['has_more'] is False
    db_test(scenario)
