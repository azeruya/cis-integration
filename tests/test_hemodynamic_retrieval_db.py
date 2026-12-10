from datetime import timedelta
from decimal import Decimal

from app.services.observation_service import (
    retrieve_latest_observation, retrieve_historical_observations,
)
from tests.test_admission_service import db_test, event_payload, configure_identity
from tests.test_observation_retrieval_repository import (
    create_test_admission, seed_observation_group,
    SENDER_APPLICATION, SENDER_FACILITY,
)


def test_category_retrieval_and_pagination(event_payload):
    async def scenario(connection):
        event, admission = await create_test_admission(connection, event_payload)
        admitted = event.data.admission.admitted_at
        scope = dict(source_system=event.source_system, facility_code=event.facility_code,
                     visit_number=event.data.admission.visit_number,
                     sender_application=SENDER_APPLICATION, sender_facility=SENDER_FACILITY)

        async def seed_art(minutes, value, status="F"):
            seeded = await seed_observation_group(
                connection, event, admission, observed_at=admitted + timedelta(minutes=minutes),
                value=Decimal(value), result_status=status,
            )
            # Start with the shared valid HR seed, then replace its metric and metadata.
            await connection.execute('''
                UPDATE observations SET observation_code='150037',
                    observation_text='MDC_PRESS_BLD_ART_ABP_SYS',
                    sub_id='1.1.1.150037', containment_system_id='1',
                    containment_virtual_device_id='1', containment_channel_id='1',
                    containment_metric_id='150037', containment_extension_id=NULL,
                    units_code='266016', units_text='MDC_DIM_MMHG', units_coding_system='MDC'
                WHERE observation_id=$1
            ''', seeded['observation_id'])
            return seeded

        older = await seed_art(10, "118")
        newer = await seed_art(20, "125", "R")
        basic = await seed_observation_group(connection, event, admission,
                                            observed_at=admitted + timedelta(minutes=30))
        latest_hemo = await retrieve_latest_observation(connection, **scope, category="hemodynamics")
        assert latest_hemo['observation_group_id'] == str(newer['group_id'])
        assert latest_hemo['groups'][0]['values']['arterial_systolic'] == Decimal('125')
        latest_basic = await retrieve_latest_observation(connection, **scope)
        assert latest_basic['observation_group_id'] == str(basic['group_id'])
        assert len(latest_basic['vital_signs']) == 8
        params = dict(start_date=admitted.date(), end_date=admitted.date(), limit=1,
                      category="hemodynamics")
        first = await retrieve_historical_observations(connection, **scope, **params)
        second = await retrieve_historical_observations(connection, **scope, **params, offset=1)
        assert first['records'][0]['observation_group_id'] == str(older['group_id'])
        assert first['pagination']['has_more'] is True
        assert second['records'][0]['observation_group_id'] == str(newer['group_id'])
        assert second['pagination']['has_more'] is False
    db_test(scenario)
