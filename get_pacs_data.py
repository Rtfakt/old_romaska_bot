import os

from pynetdicom import AE
from pynetdicom.sop_class import PatientRootQueryRetrieveInformationModelFind
from pydicom.dataset import Dataset
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

class PACSQuery:
    def __init__(self):
        self.pacs_ip = os.getenv('PACS_IP')
        self.pacs_port = int(os.getenv('PACS_PORT'))
        self.pacs_ae_title = os.getenv('PACS_AE_TITLE')
        self.client_ae_title = os.getenv('CLIENT_AE_TITLE')
        self.today = datetime.now().strftime('%Y%m%d')
        self.today_display = datetime.now().strftime('%d.%m.%Y')

    def query_pacs(self, modality, query_level='STUDY'):
        """
        Подключается к PACS серверу и получает список исследований/серий
        """
        ae = AE(ae_title=self.client_ae_title.encode())
        ae.add_requested_context(PatientRootQueryRetrieveInformationModelFind)

        ds = Dataset()
        ds.QueryRetrieveLevel = query_level
        ds.Modality = modality if modality != 'ALL' else ''
        ds.StudyDate = self.today

        # Базовые поля пациента
        ds.PatientID = ''
        ds.PatientName = ''

        # Дополнительные поля для STUDY уровня
        if query_level == 'STUDY':
            ds.StudyDescription = ''
            ds.StudyID = ''
            if modality in ['CT', 'MR']:
                ds.BodyPartExamined = ''

        image_data = []

        try:
            assoc = ae.associate(
                self.pacs_ip,
                self.pacs_port,
                ae_title=self.pacs_ae_title
            )

            if assoc.is_established:
                print(f'✅ Подключение к PACS установлено. Поиск {modality} исследований за {self.today_display}...')
                responses = assoc.send_c_find(ds, PatientRootQueryRetrieveInformationModelFind)

                count = 0
                for status, identifier in responses:
                    if status:
                        status_code = status.Status

                        if status_code == 0xFF00:  # Pending - найден новый результат
                            if identifier:
                                count += 1
                                # Формируем информацию в зависимости от уровня запроса
                                image_info = {
                                    'patient_name': str(getattr(identifier, 'PatientName', 'Не указано')),
                                    'patient_id': str(getattr(identifier, 'PatientID', 'Не указан')),
                                    'modality': str(getattr(identifier, 'Modality', modality)),
                                    'study_date': str(getattr(identifier, 'StudyDate', 'Не указана')),
                                }

                                # Добавляем поля в зависимости от уровня запроса
                                if query_level == 'STUDY':
                                    image_info['study_description'] = str(
                                        getattr(identifier, 'StudyDescription', 'Не указано'))
                                    image_info['study_id'] = str(getattr(identifier, 'StudyID', 'Не указан'))
                                    if modality in ['CT', 'MR']:
                                        image_info['body_part_examined'] = str(
                                            getattr(identifier, 'BodyPartExamined', 'Не указана'))
                                elif query_level == 'SERIES':
                                    image_info['series_description'] = str(
                                        getattr(identifier, 'SeriesDescription', 'Не указано'))

                                image_data.append(image_info)

                        elif status_code == 0x0000:  # Success - поиск завершен
                            print(f'✅ Поиск завершен. Найдено записей {modality}: {count}')
                            break
                        elif status_code & 0xF000 == 0xC000:  # Ошибка
                            print(f'❌ Ошибка при поиске: {status_code:04x}')
                            break

                assoc.release()
            else:
                print(f'❌ Не удалось установить подключение к PACS серверу')

        except Exception as e:
            print(f'❌ Ошибка при подключении: {e}')

        return image_data


class StatisticsCalculator:
    @staticmethod
    def format_patient_name(patient_name):
        """Форматирует имя пациента из DICOM формата в читаемый вид"""
        if not patient_name or patient_name == 'Не указано':
            return 'Не указано'

        parts = str(patient_name).split('^')
        parts = [part.strip() for part in parts if part.strip()]

        if not parts:
            return 'Не указано'
        if len(parts) == 1:
            return parts[0]
        if len(parts) == 2:
            return f"{parts[0]} {parts[1]}"
        if len(parts) >= 3:
            return f"{parts[0]} {parts[1]} {parts[2]}"

        return patient_name

    @staticmethod
    def extract_surname(patient_name):
        """Извлекает фамилию из DICOM формата имени пациента"""
        if not patient_name or patient_name == 'Не указано':
            return None

        parts = str(patient_name).split('^')
        if parts and parts[0].strip():
            return parts[0].strip()

        return None

    @staticmethod
    def count_studies_from_description(study_description):
        """Считает количество исследований на основе поля study_description"""
        if not study_description or study_description == 'Не указано':
            return 1

        plus_count = study_description.count('+')
        return plus_count + 1

    @staticmethod
    def merge_study_fields(existing_study, new_study):
        """Объединяет поля исследований для одного пациента"""
        # Объединяем описание исследования
        existing_desc = existing_study['study_description']
        new_desc = new_study['study_description']

        if existing_desc != new_desc and new_desc not in existing_desc:
            if existing_desc and new_desc:
                existing_study['study_description'] = f"{existing_desc}, {new_desc}"
            elif new_desc:
                existing_study['study_description'] = new_desc

        # Объединяем анатомическую область
        existing_body = existing_study.get('body_part_examined', '')
        new_body = new_study.get('body_part_examined', '')
        if existing_body != new_body and new_body not in existing_body:
            if existing_body and new_body:
                existing_study['body_part_examined'] = f"{existing_body}, {new_body}"
            elif new_body:
                existing_study['body_part_examined'] = new_body

        # Объединяем ID исследования
        existing_id = existing_study['study_id']
        new_id = new_study['study_id']
        if existing_id != new_id and new_id not in existing_id:
            if existing_id and new_id:
                existing_study['study_id'] = f"{existing_id}, {new_id}"
            elif new_id:
                existing_study['study_id'] = new_id

        return existing_study


class RFStatistics(StatisticsCalculator):
    """Статистика для RF исследований"""

    def calculate(self, images):
        """Считает статистику по RF исследованиям"""
        today_str = datetime.now().strftime('%Y%m%d')
        rf_images = [
            img for img in images
            if img['modality'] == 'RF' and img.get('study_date', '') == today_str
        ]

        print(f"📊 Всего RF исследований за сегодня: {len(rf_images)}")

        if not rf_images:
            return {
                'unique_patients': 0,
                'total_images': 0,
                'patients': set()
            }

        patients = set()
        for image in rf_images:
            patient_name = image['patient_name']
            if patient_name != 'Не указано' and patient_name != '':
                formatted_name = self.format_patient_name(patient_name)
                patients.add(formatted_name)

        return {
            'unique_patients': len(patients),
            'total_images': len(rf_images),
            'patients': patients
        }


class MGStatistics(StatisticsCalculator):
    """Статистика для MG исследований"""

    def calculate(self, images):
        """Считает статистику по MG исследованиям"""
        today_str = datetime.now().strftime('%Y%m%d')
        mg_images = [
            img for img in images
            if img['modality'] == 'MG' and img.get('study_date', '') == today_str
        ]

        print(f"📊 Всего MG исследований за сегодня: {len(mg_images)}")

        if not mg_images:
            return {
                'total_studies': 0,
                'unique_patients': 0
            }

        unique_surnames = set()
        for image in mg_images:
            surname = self.extract_surname(image['patient_name'])
            if surname:
                unique_surnames.add(surname)

        return {
            'total_studies': len(mg_images),
            'unique_patients': len(unique_surnames)
        }


class CTStatistics(StatisticsCalculator):
    """Статистика для CT исследований"""

    def calculate(self, images):
        """Считает статистику по CT исследованиям"""
        today_str = datetime.now().strftime('%Y%m%d')
        ct_images = [
            img for img in images
            if img['modality'] == 'CT' and img.get('study_date', '') == today_str
        ]

        print(f"📊 Всего записей CT исследований за сегодня: {len(ct_images)}")

        if not ct_images:
            return {
                'total_studies': 0,
                'unique_patients': 0,
                'studies_details': []
            }

        # Группируем исследования по фамилиям пациентов
        patients_by_surname = {}
        for image in ct_images:
            surname = self.extract_surname(image['patient_name'])
            if not surname:
                surname = 'Неизвестно'

            if surname in patients_by_surname:
                patients_by_surname[surname] = self.merge_study_fields(patients_by_surname[surname], image)
            else:
                patients_by_surname[surname] = {
                    'patient_name': image['patient_name'],
                    'patient_id': image['patient_id'],
                    'study_description': image['study_description'],
                    'body_part_examined': image.get('body_part_examined', ''),
                    'study_id': image['study_id'],
                    'study_date': image['study_date']
                }

        print(f"📊 Уникальных пациентов после группировки: {len(patients_by_surname)}")

        # Считаем количество исследований для каждого пациента
        total_study_count = 0
        studies_details = []
        for surname, patient_data in patients_by_surname.items():
            study_count = self.count_studies_from_description(patient_data['study_description'])
            total_study_count += study_count
            patient_data['study_count'] = study_count
            studies_details.append(patient_data)

        print(f"📊 Реальное количество исследований (с учётом '+' в описании): {total_study_count}")

        return {
            'total_studies': total_study_count,
            'unique_patients': len(patients_by_surname),
            'studies_details': studies_details
        }


class MRStatistics(StatisticsCalculator):
    """Статистика для MR исследований"""

    def calculate(self, images):
        """Считает статистику по MR исследованиям"""
        today_str = datetime.now().strftime('%Y%m%d')
        mr_images = [
            img for img in images
            if img['modality'] == 'MR' and img.get('study_date', '') == today_str
        ]

        print(f"📊 Всего записей MR исследований за сегодня: {len(mr_images)}")

        if not mr_images:
            return {
                'total_studies': 0,
                'unique_patients': 0,
                'studies_details': []
            }

        # Группируем исследования по фамилиям пациентов
        patients_by_surname = {}
        for image in mr_images:
            surname = self.extract_surname(image['patient_name'])
            if not surname:
                surname = 'Неизвестно'

            if surname in patients_by_surname:
                patients_by_surname[surname] = self.merge_study_fields(patients_by_surname[surname], image)
            else:
                patients_by_surname[surname] = {
                    'patient_name': image['patient_name'],
                    'patient_id': image['patient_id'],
                    'study_description': image['study_description'],
                    'body_part_examined': image.get('body_part_examined', ''),
                    'study_id': image['study_id'],
                    'study_date': image['study_date']
                }

        print(f"📊 Уникальных пациентов после группировки: {len(patients_by_surname)}")

        # Считаем количество исследований для каждого пациента
        total_study_count = 0
        studies_details = []
        for surname, patient_data in patients_by_surname.items():
            study_count = self.count_studies_from_description(patient_data['study_description'])
            total_study_count += study_count
            patient_data['study_count'] = study_count
            studies_details.append(patient_data)

        print(f"📊 Реальное количество исследований (с учётом '+' в описании): {total_study_count}")

        return {
            'total_studies': total_study_count,
            'unique_patients': len(patients_by_surname),
            'studies_details': studies_details
        }


def get_modality_statistics(modality, query_level='STUDY'):
    """
    Получает статистику для указанной модальности за сегодня
    """
    pacs_query = PACSQuery()

    print(f"🔄 Получение данных {modality} с PACS за {pacs_query.today_display}...")
    data = pacs_query.query_pacs(modality, query_level)

    if not data:
        print(f"❌ Не получено данных {modality} от PACS")
        return None

    # Выбираем соответствующий класс статистики
    if modality == 'RF':
        stats_calc = RFStatistics()
    elif modality == 'MG':
        stats_calc = MGStatistics()
    elif modality == 'CT':
        stats_calc = CTStatistics()
    elif modality == 'MR':
        stats_calc = MRStatistics()
    else:
        print(f"❌ Неподдерживаемая модальность: {modality}")
        return None

    print(f"🔄 Расчет статистики по {modality} исследованиям...")
    return stats_calc.calculate(data)